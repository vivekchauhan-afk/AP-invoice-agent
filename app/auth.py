"""Authentication & role-based access (segregation of duties).

Roles
  clerk     AP Clerk — submits invoices and sees only the invoices they submitted.
  reviewer  AP Reviewer / Admin — sees everything, resolves held invoices, changes policy, runs the eval.

Design choices (kept dependency-free on purpose):
  • Passwords: PBKDF2-HMAC-SHA256, 200k iterations, per-user random salt; constant-time comparison.
  • Sessions: HMAC-SHA256-signed token in an HttpOnly, SameSite=Lax cookie, with an expiry — one cookie per portal
    (/user and /admin), so the two dashboards are signed in and out independently.
  • Brute force: 5 failed logins for a username → locked for 60 s.
  • Every permission is enforced on the SERVER (FastAPI dependencies). Hiding a button in the UI is
    a convenience, never the control.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from typing import Any, Literal, Optional
from urllib.parse import urlparse

from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel

from app.config import settings

Role = Literal["clerk", "reviewer"]
PBKDF2_ITERATIONS = 200_000
ROLE_LABELS = {"clerk": "AP Clerk", "reviewer": "Admin"}

# Two portals: /user (AP Clerks) and /admin (Reviewers). Each portal has its OWN session cookie, so one browser can be
# signed in as a user in one tab and as an admin in another (handy for the demo), and a user session can never be
# presented on the admin portal. The browser says which portal it's on with the X-Portal header.
SIDES = ("user", "admin")
ROLE_SIDE = {"clerk": "user", "reviewer": "admin"}
COOKIE_NAMES = {"user": "ap_session_user", "admin": "ap_session_admin"}

DEMO_USERS = [
    # username, display name, role  (user-portal demo accounts; password = settings.demo_clerk_password)
    ("clerk", "Priya Sharma", "clerk"),
    ("clerk2", "Rahul Verma", "clerk"),
]


def admin_account() -> tuple[str, str, str]:
    """The single admin (username, display name, role). Only this account can use the Admin portal."""
    return settings.admin_username.strip().lower(), settings.admin_display_name, "reviewer"


def all_seeded_accounts() -> list[tuple[str, str, str]]:
    return [*DEMO_USERS, admin_account()]


class CurrentUser(BaseModel):
    username: str
    display_name: str
    role: Role

    @property
    def is_reviewer(self) -> bool:
        return self.role == "reviewer"


# ── passwords ─────────────────────────────────────────────────────────────────────


def hash_password(password: str, salt: Optional[bytes] = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt_hex, digest_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


# ── session tokens ────────────────────────────────────────────────────────────────

_secret_lock = threading.Lock()
_secret_cache: Optional[bytes] = None


def _secret() -> bytes:
    """SESSION_SECRET from .env, else a random one generated once and kept in data/.session_secret."""
    global _secret_cache
    with _secret_lock:
        if _secret_cache is None:
            if settings.session_secret:
                _secret_cache = settings.session_secret.encode("utf-8")
            else:
                path = settings.data_dir / ".session_secret"
                if not path.exists():
                    path.write_text(secrets.token_hex(32), encoding="utf-8")
                _secret_cache = path.read_text(encoding="utf-8").strip().encode("utf-8")
        return _secret_cache


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make_token(username: str, role: str, hours: Optional[int] = None, now: Optional[float] = None) -> str:
    payload = {"u": username, "r": role, "exp": int((now or time.time()) + 3600 * (hours or settings.session_hours))}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = _b64(hmac.new(_secret(), body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{sig}"


def read_token(token: str, now: Optional[float] = None) -> Optional[dict[str, Any]]:
    """Return the payload if the signature is valid and the token hasn't expired, else None."""
    try:
        body, sig = token.split(".", 1)
        expected = _b64(hmac.new(_secret(), body.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_unb64(body))
        if int(payload.get("exp", 0)) < (now or time.time()):
            return None
        return payload
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


# ── login throttling ──────────────────────────────────────────────────────────────

MAX_FAILURES = 5
LOCK_SECONDS = 60
_failures: dict[str, list[float]] = {}
_fail_lock = threading.Lock()


def seconds_locked(username: str) -> int:
    with _fail_lock:
        recent = [t for t in _failures.get(username, []) if time.time() - t < LOCK_SECONDS]
        _failures[username] = recent
        if len(recent) >= MAX_FAILURES:
            return int(LOCK_SECONDS - (time.time() - recent[0])) + 1
        return 0


def record_failure(username: str) -> None:
    with _fail_lock:
        _failures.setdefault(username, []).append(time.time())


def clear_failures(username: str) -> None:
    with _fail_lock:
        _failures.pop(username, None)


# ── demo accounts ─────────────────────────────────────────────────────────────────


def ensure_demo_users(db) -> None:
    """Create/refresh the demo user accounts and the single admin so passwords always match .env (or the
    defaults), then remove every other admin account: there is exactly ONE admin login."""
    admin_user = admin_account()[0]
    for username, name, role in all_seeded_accounts():
        password = settings.admin_password if role == "reviewer" else settings.demo_clerk_password
        existing = db.get_user(username)
        if (existing and existing["role"] == role and existing["display_name"] == name
                and verify_password(password, existing["password_hash"])):
            continue
        db.upsert_user(username, name, role, hash_password(password))
    db.delete_reviewers_except(admin_user)


def is_the_admin(username: str) -> bool:
    return username.strip().lower() == admin_account()[0]


def clerk_password_is_default() -> bool:
    return settings.demo_clerk_password == "clerk-demo-2026"


def admin_password_is_default() -> bool:
    return settings.admin_password == "admin-demo-2026"


def using_default_passwords() -> bool:
    return clerk_password_is_default() and admin_password_is_default()


# ── cookie helpers & FastAPI dependencies ────────────────────────────────────────


def is_https(request: Request) -> bool:
    """True when the browser reached us over HTTPS — directly, or through a hosting proxy (Hugging Face, Render…)."""
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return (proto or request.url.scheme) == "https"


def _write_cookie(response: Response, name: str, value: str, max_age: int, https: bool) -> None:
    """Local http → SameSite=Lax. Hosted https → Secure; SameSite=None; Partitioned, so the login also works when the
    app is shown inside another site's frame (the Hugging Face Space page embeds the app in an iframe).
    SameSite=None is made safe by the CSRF check in main.py (state-changing calls need a custom header).
    Written by hand because Starlette only emits `Partitioned` on Python 3.14+. Values are base64url tokens (or
    empty), so no quoting is needed."""
    parts = [f"{name}={value}", "Path=/", f"Max-Age={max_age}", "HttpOnly"]
    if max_age <= 0:
        parts.append("Expires=Thu, 01 Jan 1970 00:00:00 GMT")
    parts += ["Secure", "SameSite=None", "Partitioned"] if https else ["SameSite=Lax"]
    response.headers.append("set-cookie", "; ".join(parts))


def set_session_cookie(response: Response, token: str, side: str, https: bool = False) -> None:
    _write_cookie(response, COOKIE_NAMES[side], token, 3600 * settings.session_hours, https)


def clear_session_cookie(response: Response, side: Optional[str] = None, https: bool = False) -> None:
    for s in ([side] if side else SIDES):
        _write_cookie(response, COOKIE_NAMES[s], "", 0, https)


def client_ip(request: Request) -> str:
    """Best-effort caller IP (first X-Forwarded-For hop behind a proxy). Used only for rate limiting."""
    fwd = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return fwd or (request.client.host if request.client else "unknown")


def request_side(request: Request) -> Optional[str]:
    """Which portal the request comes from: the X-Portal header (API calls), else the page URL in Referer
    (PDF previews loaded by <iframe>), else unknown."""
    side = request.headers.get("x-portal", "").strip().lower()
    if side in SIDES:
        return side
    path = urlparse(request.headers.get("referer", "")).path.rstrip("/")
    for s in SIDES:
        if path == f"/{s}" or path.startswith(f"/{s}/"):
            return s
    return None


def get_db_from_app(request: Request):
    return request.app.state.db


def current_user(request: Request) -> CurrentUser:
    side = request_side(request)
    # Unknown portal → try the user cookie first (least privilege), then the admin one.
    candidates = [side] if side else ["user", "admin"]
    payload = None
    for s in candidates:
        token = request.cookies.get(COOKIE_NAMES[s])
        p = read_token(token) if token else None
        if p and ROLE_SIDE.get(p.get("r")) == s:  # an admin cookie must hold a reviewer token, and vice versa
            payload = p
            break
    if not payload:
        raise HTTPException(401, "Please sign in.")
    user = get_db_from_app(request).get_user(payload["u"])
    if not user or user["role"] != payload["r"]:  # account removed or role changed → old session is invalid
        raise HTTPException(401, "Your session is no longer valid. Please sign in again.")
    if user["role"] == "reviewer" and not is_the_admin(user["username"]):  # belt and braces: one admin only
        raise HTTPException(401, "Your session is no longer valid. Please sign in again.")
    return CurrentUser(username=user["username"], display_name=user["display_name"], role=user["role"])


def require_reviewer(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    if not user.is_reviewer:
        raise HTTPException(403, "Only an AP Reviewer can do this.")
    return user
