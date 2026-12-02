"""API-level tests for sign-in, sign-up, the two portals and the single admin (no LLM / network calls).

Runs the real FastAPI app against a throwaway database.
"""

import os
import tempfile
import time
import unittest
from pathlib import Path

# Point the app at a temporary database BEFORE it is imported (env vars beat .env in pydantic-settings).
_TMP = Path(tempfile.mkdtemp())
os.environ["DATABASE_PATH"] = str(_TMP / "api_test.db")
os.environ["SESSION_SECRET"] = "test-secret-not-for-production"

from fastapi.testclient import TestClient  # noqa: E402

from app import auth  # noqa: E402
from app.main import app, db  # noqa: E402

CLERK = ("clerk", "clerk-demo-2026")
REVIEWER = ("admin", "admin-demo-2026")  # the one and only admin account


def _client(creds=None) -> TestClient:
    # X-Requested-With stands in for the X-Portal header the real pages send (the CSRF check needs one of them)
    c = TestClient(app, headers={"X-Requested-With": "test"})
    c.__enter__()  # run lifespan (seed data + demo users)
    if creds:
        r = c.post("/api/auth/login", json={"username": creds[0], "password": creds[1]})
        assert r.status_code == 200, r.text
    return c


def _held_run(run_id: str, submitted_by: str) -> None:
    db.save_run({
        "run_id": run_id, "created_at": "2026-12-01T10:00:00Z", "filename": "x.pdf", "file_path": "",
        "file_sha256": run_id, "is_seeded_history": 0, "vendor_id": "VND-1002",
        "vendor_name_extracted": "Vanguard", "invoice_number": run_id, "invoice_number_norm": run_id,
        "invoice_date": "2026-11-20", "po_number": "PO-2026-0425", "currency": "USD", "subtotal_amount": 100.0,
        "tax_amount": 0.0, "total_amount": 100.0, "extraction_method": "digital_text",
        "decision": "HOLD_FOR_REVIEW", "decision_label": "Held", "severity": "warning", "executive_summary": "",
        "savings_protected": 100.0, "processing_ms": 1, "model_used": "test", "reason_codes_json": '["OVER_TOLERANCE"]',
        "review_status": "PENDING", "submitted_by": submitted_by, "result_json": "{}",
    })


class TestPasswordsAndTokens(unittest.TestCase):
    def test_password_hashing(self):
        h = auth.hash_password("s3cret")
        self.assertTrue(h.startswith("pbkdf2_sha256$"))
        self.assertTrue(auth.verify_password("s3cret", h))
        self.assertFalse(auth.verify_password("wrong", h))
        self.assertNotEqual(h, auth.hash_password("s3cret"))  # random salt

    def test_token_tamper_and_expiry(self):
        tok = auth.make_token("clerk", "clerk")
        self.assertEqual(auth.read_token(tok)["u"], "clerk")
        body, sig = tok.split(".")
        forged = auth._b64(b'{"u":"reviewer","r":"reviewer","exp":9999999999}') + "." + sig
        self.assertIsNone(auth.read_token(forged))  # role escalation by editing the cookie fails
        expired = auth.make_token("clerk", "clerk", hours=1, now=time.time() - 7200)
        self.assertIsNone(auth.read_token(expired))


