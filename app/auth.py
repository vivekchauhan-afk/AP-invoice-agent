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


