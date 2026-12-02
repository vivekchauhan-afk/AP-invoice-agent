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


