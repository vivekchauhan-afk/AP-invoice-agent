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


# ── auth ──────────────────────────────────────────────────────────────────────────
@app.get("/api/auth/config")
def auth_config():
    # Usernames + roles only — passwords are never sent by the API (they're in README/.env). An account is hinted
    # only while its password is still the published default: once ADMIN_PASSWORD is changed for a public deploy,
    # the admin hint disappears while the harmless demo user accounts stay listed.
    shown = [(u, n, r) for u, n, r in all_seeded_accounts()
             if (admin_password_is_default() if r == "reviewer" else clerk_password_is_default())]
    return {"show_demo_accounts": bool(shown),
            "admin_signup_enabled": False,  # exactly one admin account; it's configured in .env, never signed up
            "demo_accounts": [{"username": u, "name": n, "side": ROLE_SIDE[r], "role": ROLE_LABELS[r]} for u, n, r in shown]}


def _wrong_side(role: str, side: Optional[str]) -> Optional[str]:
    if side is None or SIDE_ROLE[side] == role:
        return None
    if side == "admin":
        return "This is a user account, so it can't open the Admin side. Use the User tab."
    return "This is an admin account. Use the Admin tab."


@app.post("/api/auth/login")
def login(body: LoginRequest, request: Request, response: Response):
    username = body.username.strip().lower()
    wait = seconds_locked(username)
    if wait:
        raise HTTPException(429, f"Too many failed attempts. Try again in {wait} seconds.")
    user = db.get_user(username)
    if not user or not verify_password(body.password, user["password_hash"]):
        record_failure(username)
        raise HTTPException(401, "Wrong username or password.")
    clear_failures(username)
    # Checked only after the password is verified, so this message never reveals which usernames exist.
    msg = _wrong_side(user["role"], body.side)
    if msg:
        raise HTTPException(403, msg)
    set_session_cookie(response, make_token(user["username"], user["role"]), ROLE_SIDE[user["role"]], is_https(request))
    return _user_out(CurrentUser(username=user["username"], display_name=user["display_name"], role=user["role"]))


@app.post("/api/auth/signup")
def signup(body: SignupRequest, request: Request, response: Response):
    """User sign-up is open and always creates an AP Clerk. There is no admin sign-up: the Admin portal has exactly
    one account (ADMIN_USERNAME / ADMIN_PASSWORD in .env), so nobody can make themselves an approver."""
    if body.side == "admin":
        raise HTTPException(403, "There's only one admin account, so admin sign-up isn't available. Use the admin login.")
    key = f"signup:{client_ip(request)}"  # once the app is public: at most 5 new accounts per minute per address
    wait = seconds_locked(key)
    if wait:
        raise HTTPException(429, f"Too many new accounts from this address. Try again in {wait} seconds.")
    role = "clerk"
    username = body.username.strip().lower()
    display = " ".join(body.display_name.split())
    if not db.create_user(username, display, role, hash_password(body.password)):
        raise HTTPException(409, "That username is already taken. Pick another one.")
    record_failure(key)  # counts sign-ups (the throttle helper just counts events in a window)
    set_session_cookie(response, make_token(username, role), body.side, is_https(request))  # signed in straight away
    return _user_out(CurrentUser(username=username, display_name=display, role=role))


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    # Logs out only the portal you're on (the other tab's session stays); unknown portal → both.
    clear_session_cookie(response, request_side(request), is_https(request))
    return {"status": "signed_out"}


@app.get("/api/auth/me")
def me(user: CurrentUser = Depends(current_user)):
    return _user_out(user)


# ── meta ──────────────────────────────────────────────────────────────────────────
@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "groq_configured": bool(settings.groq_api_key),
        "models": {
            "extraction": db.get_rules_config().groq_model,
            "fallback": settings.groq_fallback_model,
            "explanation": settings.groq_explain_model,
            "guard": settings.groq_guard_model,
        },
        "stages": [{"index": i, "key": k, "title": t} for i, (k, t) in enumerate(STAGES, 1)],
        "reason_labels": REASON_LABELS,
    }


@app.get("/api/dashboard")
def dashboard(user: CurrentUser = Depends(current_user)):
    scope = _scope(user)
    return {
        "scope": "all" if scope is None else "mine",
        "metrics": db.get_dashboard_metrics(submitted_by=scope),
        # seeded sample history belongs to nobody, so clerks never see it
        "runs": db.list_runs(include_seeded=user.is_reviewer, submitted_by=scope),
        "samples": _manifest(),
        "rules_config": db.get_rules_config().model_dump() if user.is_reviewer else None,
    }


@app.get("/api/ledger", dependencies=SIGNED_IN)
def ledger():
    vendors = db.list_vendors()
    for v in vendors:  # only the last 4 digits of bank accounts ever leave the server
        acct = v.get("bank_account") or ""
        v["bank_account"] = f"****{acct[-4:]}" if acct else ""
    return {"vendors": vendors, "purchase_orders": db.list_purchase_orders()}


# ── runs & review ─────────────────────────────────────────────────────────────────
@app.get("/api/runs/{run_id}")
def run_detail(run_id: str, user: CurrentUser = Depends(current_user)):
    run = db.get_run(run_id)
    if not run or (not user.is_reviewer and run.get("submitted_by") != user.username):
        raise HTTPException(404, "Run not found")  # 404 (not 403) so clerks can't probe other people's runs
    return run


@app.get("/api/review-queue", dependencies=ADMIN_ONLY)
def review_queue():
    runs = [r for r in db.list_runs(include_seeded=False, include_result=True) if r["decision"] == "HOLD_FOR_REVIEW"]
    return {"pending": [r for r in runs if r["review_status"] == "PENDING"],
            "resolved": [r for r in runs if r["review_status"] in ("APPROVED", "REJECTED")]}


@app.post("/api/runs/{run_id}/review")
def review(run_id: str, body: ReviewAction, user: CurrentUser = Depends(require_reviewer)):
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    # The admin has the final say on every held invoice: approve (pay) or reject. The decision, the admin's
    # name, the time and the note are stored and shown to the user who submitted it.
    try:
        updated = db.review_run(run_id, body.action, user.display_name, body.note)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return updated


# ── rules (reviewer only) ─────────────────────────────────────────────────────────
@app.get("/api/settings/rules", dependencies=ADMIN_ONLY)
def get_rules():
    return db.get_rules_config().model_dump()


@app.put("/api/settings/rules", dependencies=ADMIN_ONLY)
def put_rules(payload: BusinessRulesConfig):
    return db.save_rules_config(payload).model_dump()


@app.post("/api/demo/reset", dependencies=ADMIN_ONLY)
def reset_demo():
    seed_database(db, reset=True)
    for item in settings.uploads_dir.iterdir():
        if item.name == ".gitkeep":
            continue
        if item.is_file():
            item.unlink(missing_ok=True)
        elif item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
    return {"status": "reset", "metrics": db.get_dashboard_metrics()}


# ── evaluation (reviewer only) ────────────────────────────────────────────────────
@app.get("/api/eval", dependencies=ADMIN_ONLY)
def get_eval():
    return {"state": eval_state(), "results": load_results()}


@app.post("/api/eval/run", dependencies=ADMIN_ONLY)
def run_eval():
    started = start_background_eval()
    return {"started": started, "state": eval_state()}


# ── files (signed-in) ─────────────────────────────────────────────────────────────
def _safe_file(base: Path, filename: str, suffixes: tuple[str, ...]) -> Path:
    target = base / Path(filename).name
    if not target.exists() or target.suffix.lower() not in suffixes:
        raise HTTPException(404, "File not found")
    return target


@app.get("/api/samples/{filename}", dependencies=SIGNED_IN)
def sample_pdf(filename: str):
    return FileResponse(_safe_file(settings.samples_dir, filename, (".pdf",)), media_type="application/pdf")


@app.get("/api/uploads/{filename}", dependencies=SIGNED_IN)
def uploaded_pdf(filename: str):
    return FileResponse(_safe_file(settings.uploads_dir, filename, (".pdf",)), media_type="application/pdf")


@app.get("/api/previews/{filename}", dependencies=SIGNED_IN)
def preview(filename: str):
    return FileResponse(_safe_file(settings.uploads_dir / "previews", filename, (".png",)), media_type="image/png")


# ── processing (SSE, signed-in) ───────────────────────────────────────────────────
@app.post("/api/process/sample")
def process_sample(req: SampleRunRequest, user: CurrentUser = Depends(current_user)):
    target = _safe_file(settings.samples_dir, req.filename, (".pdf",))
    return StreamingResponse(
        _detached(run_invoice_pipeline_stream(target, db, model_override=req.model, reasoning_override=req.reasoning_effort,
                                              submitted_by=user.username)),
        media_type="text/event-stream", headers=SSE_HEADERS,
    )


@app.post("/api/process/upload")
async def process_upload(
    file: UploadFile = File(...),
    model: Optional[str] = Form(default=None),
    reasoning_effort: Optional[str] = Form(default=None),
    user: CurrentUser = Depends(current_user),
):
    if model is not None and model not in ALLOWED_MODELS:
        raise HTTPException(400, f"Unsupported model. Choose one of: {', '.join(ALLOWED_MODELS)}.")
    if reasoning_effort is not None and reasoning_effort not in ("low", "medium", "high"):
        raise HTTPException(400, "reasoning_effort must be low, medium or high.")
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are accepted.")
    raw = await file.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise HTTPException(413, f"File exceeds {MAX_FILE_BYTES // (1024 * 1024)} MB.")
    if not raw.startswith(b"%PDF"):
        raise HTTPException(400, "Uploaded file is not a valid PDF document.")
    safe_stem = "".join(c if c.isalnum() or c in "-_." else "_" for c in Path(file.filename).name)
    dest = settings.uploads_dir / f"{uuid.uuid4().hex[:8]}_{safe_stem}"
    dest.write_bytes(raw)
    return StreamingResponse(
        _detached(run_invoice_pipeline_stream(dest, db, model_override=model, reasoning_override=reasoning_effort,
                                              submitted_by=user.username)),
        media_type="text/event-stream", headers=SSE_HEADERS,
    )


# ── SPA ───────────────────────────────────────────────────────────────────────────
@app.get("/{full_path:path}", response_class=HTMLResponse, include_in_schema=False)
def spa(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(404, "Not found")
    index = FRONTEND_DIST / "index.html"
    if not index.exists():
        return HTMLResponse(
            "<h2>Frontend not built.</h2><p>Run <code>cd frontend && npm install && npm run build</code>.</p>",
            status_code=503,
        )
    candidate = (FRONTEND_DIST / full_path).resolve()
    if full_path and candidate.is_file() and FRONTEND_DIST.resolve() in candidate.parents:
        return FileResponse(candidate)
    return HTMLResponse(index.read_text(encoding="utf-8"))
