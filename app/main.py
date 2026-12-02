"""FastAPI server: sign-in, SSE pipeline runs, role-scoped dashboards, review queue, ledger, rules, evaluation.

Access model (enforced here, on the server):
  public            /api/health, /api/auth/login|signup|config, the SPA shell
                    (sign-up is for the User portal only → AP Clerk)
  any signed-in     process invoices, own dashboard & runs, vendors & POs (read-only), PDFs/previews
  admin (one only)  everyone's runs, review queue + final approve/reject, rules, demo reset, evaluation
                    — a single account set by ADMIN_USERNAME / ADMIN_PASSWORD; no admin sign-up
"""

from contextlib import asynccontextmanager
import json
from pathlib import Path
import queue
import shutil
import threading
from typing import Iterator, Literal, Optional
import uuid

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile # pyright: ignore[reportMissingImports]
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse # type: ignore
from fastapi.staticfiles import StaticFiles # type: ignore
from pydantic import BaseModel, Field

from app.auth import (
    ROLE_LABELS,
    all_seeded_accounts,
    ROLE_SIDE,
    CurrentUser,
    request_side,
    clear_failures,
    clear_session_cookie,
    client_ip,
    current_user,
    is_https,
    ensure_demo_users,
    hash_password,
    make_token,
    record_failure,
    require_reviewer,
    seconds_locked,
    set_session_cookie,
    admin_password_is_default,
    clerk_password_is_default,
    verify_password,
)
from app.config import BASE_DIR, BusinessRulesConfig, settings
from app.database import LedgerDB
from app.evaluation import eval_state, load_results, start_background_eval
from app.guardrails import MAX_FILE_BYTES
from app.models import ReviewAction
from app.pipeline import STAGES, run_invoice_pipeline_stream
from app.rules_engine import REASON_LABELS
from app.seed_data import seed_database

db = LedgerDB()
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


@asynccontextmanager
async def lifespan(app_: FastAPI):  # noqa: ARG001 — FastAPI passes the app; this startup hook doesn't need it
    del app_
    seed_database(db, reset=False)
    ensure_demo_users(db)
    if admin_password_is_default() and settings.app_host not in ("127.0.0.1", "localhost"):
        print("WARNING: the app is reachable from other machines but the admin still uses the published default "
              "password. Set ADMIN_PASSWORD before sharing the link.", flush=True)
    yield


UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
CSRF_EXEMPT = {"/api/auth/login", "/api/auth/signup"}  # they create a session, they don't act inside one


class RequireAppHeader:
    """CSRF protection (pure ASGI, so SSE streaming is untouched). Every state-changing API call must carry the
    X-Portal header that the app's own pages always send. Another website can't add a custom header to a cross-site
    request without a CORS pre-flight — and there is no CORS here — so it can't approve, reject or upload as you."""

    def __init__(self, app):  # noqa: ANN001
        self.app = app

    async def __call__(self, scope, receive, send):  # noqa: ANN001
        if (scope["type"] == "http" and scope["method"] in UNSAFE_METHODS
                and scope["path"].startswith("/api/") and scope["path"] not in CSRF_EXEMPT):
            names = {k.lower() for k, _ in scope.get("headers", [])}
            if b"x-portal" not in names and b"x-requested-with" not in names:
                resp = JSONResponse({"detail": "Request blocked: it didn't come from the app's own pages."}, status_code=403)
                await resp(scope, receive, send)
                return
        await self.app(scope, receive, send)


app = FastAPI(title="AP Invoice Agent — PS-1", version="3.0.0", lifespan=lifespan)
app.state.db = db
app.add_middleware(RequireAppHeader)
# No CORS middleware on purpose: the UI is served from this same origin, so cross-site requests aren't needed.

if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")


# Route guards: the endpoint only needs "is someone signed in" / "is it the admin", not the user object itself
SIGNED_IN = [Depends(current_user)]
ADMIN_ONLY = [Depends(require_reviewer)]

ALLOWED_MODELS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b")
ModelName = Literal["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
Effort = Literal["low", "medium", "high"]


class SampleRunRequest(BaseModel):
    filename: str
    model: Optional[ModelName] = None
    reasoning_effort: Optional[Effort] = None


Side = Literal["user", "admin"]
SIDE_ROLE = {"user": "clerk", "admin": "reviewer"}


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    side: Optional[Side] = None  # which tab of the sign-in screen was used; the account's role must match it


class SignupRequest(BaseModel):
    side: Side
    username: str = Field(pattern=r"^[A-Za-z0-9._-]{3,32}$")
    display_name: str = Field(min_length=2, max_length=60)
    password: str = Field(min_length=8, max_length=256)


def _user_out(u: CurrentUser) -> dict:
    return {"username": u.username, "display_name": u.display_name, "role": u.role, "role_label": ROLE_LABELS[u.role]}


def _detached(stream: Iterator[str]) -> Iterator[str]:
    """Run the pipeline in its own thread and relay its events. If the browser disconnects (refresh, closed tab)
    the run still finishes and is saved — before, closing the tab mid-run silently lost the invoice."""
    q: "queue.Queue[object]" = queue.Queue()
    done = object()

    def worker() -> None:
        try:
            for item in stream:
                q.put(item)
        except Exception as exc:  # noqa: BLE001
            payload = json.dumps({"error": f"{type(exc).__name__}: {exc}"})
            q.put(f"event: pipeline_error\ndata: {payload}\n\n")
        finally:
            q.put(done)

    threading.Thread(target=worker, daemon=True).start()

    def relay() -> Iterator[str]:
        while True:
            item = q.get()
            if item is done:
                return
            yield item  # type: ignore[misc]

    return relay()


def _manifest() -> list[dict]:
    path = settings.samples_dir / "manifest.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def _scope(user: CurrentUser) -> Optional[str]:
    """Reviewers see every invoice; clerks see only the ones they submitted."""
    return None if user.is_reviewer else user.username


