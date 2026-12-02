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


class TestAccessControl(unittest.TestCase):
    def test_anonymous_is_blocked(self):
        c = _client()
        self.assertEqual(c.get("/api/health").status_code, 200)       # public
        self.assertEqual(c.get("/api/auth/config").status_code, 200)  # public
        for path in ["/api/dashboard", "/api/ledger", "/api/auth/me", "/api/review-queue", "/api/eval"]:
            self.assertEqual(c.get(path).status_code, 401, path)
        r = c.post("/api/process/sample", json={"filename": "01_happy_path_apex_cloud.pdf"})
        self.assertEqual(r.status_code, 401)

    def test_wrong_password_and_lockout(self):
        c = _client()
        for _ in range(auth.MAX_FAILURES):
            self.assertEqual(c.post("/api/auth/login", json={"username": "lockme", "password": "x"}).status_code, 401)
        self.assertEqual(c.post("/api/auth/login", json={"username": "lockme", "password": "x"}).status_code, 429)

    def test_config_never_returns_passwords(self):
        body = _client().get("/api/auth/config").text
        self.assertNotIn(CLERK[1], body)
        self.assertNotIn(REVIEWER[1], body)

    def test_clerk_permissions(self):
        c = _client(CLERK)
        self.assertEqual(c.get("/api/auth/me").json()["role"], "clerk")
        dash = c.get("/api/dashboard").json()
        self.assertEqual(dash["scope"], "mine")
        self.assertIsNone(dash["rules_config"])
        self.assertTrue(all(r.get("submitted_by") == "clerk" for r in dash["runs"]))
        self.assertEqual(c.get("/api/ledger").status_code, 200)
        # reviewer-only endpoints
        self.assertEqual(c.get("/api/review-queue").status_code, 403)
        self.assertEqual(c.get("/api/settings/rules").status_code, 403)
        self.assertEqual(c.put("/api/settings/rules", json={}).status_code, 403)
        self.assertEqual(c.post("/api/demo/reset").status_code, 403)
        self.assertEqual(c.post("/api/eval/run").status_code, 403)
        _held_run("RUN-CLERK-1", "clerk")
        self.assertEqual(c.post("/api/runs/RUN-CLERK-1/review", json={"action": "approve"}).status_code, 403)

    def test_clerk_cannot_see_other_peoples_runs(self):
        _held_run("RUN-OTHER-1", "someone_else")
        _held_run("RUN-MINE-1", "clerk")
        c = _client(CLERK)
        self.assertEqual(c.get("/api/runs/RUN-OTHER-1").status_code, 404)
        self.assertEqual(c.get("/api/runs/RUN-MINE-1").status_code, 200)
        ids = [r["run_id"] for r in c.get("/api/dashboard").json()["runs"]]
        self.assertIn("RUN-MINE-1", ids)
        self.assertNotIn("RUN-OTHER-1", ids)

    def test_admin_has_final_say(self):
        c = _client(REVIEWER)
        self.assertEqual(c.get("/api/dashboard").json()["scope"], "all")
        self.assertEqual(c.get("/api/review-queue").status_code, 200)
        self.assertEqual(c.get("/api/settings/rules").status_code, 200)
        # approves a user's held invoice; the audit trail records the admin
        _held_run("RUN-CLERK-2", "clerk")
        r = c.post("/api/runs/RUN-CLERK-2/review", json={"action": "approve", "note": "checked with vendor"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.json()["review_status"], r.json()["reviewed_by"]), ("APPROVED", "AP Admin"))
        self.assertEqual(c.post("/api/runs/RUN-CLERK-2/review", json={"action": "reject"}).status_code, 409)  # final
        # rejects one, and can decide on invoices the admin submitted too (there's no other admin to hand it to)
        _held_run("RUN-CLERK-3", "clerk")
        self.assertEqual(c.post("/api/runs/RUN-CLERK-3/review", json={"action": "reject", "note": "no"}).json()["review_status"], "REJECTED")
        _held_run("RUN-ADMIN-OWN", "admin")
        self.assertEqual(c.post("/api/runs/RUN-ADMIN-OWN/review", json={"action": "approve"}).status_code, 200)
        # the user sees the admin's decision on their dashboard
        u = _client(CLERK)
        row = next(x for x in u.get("/api/dashboard").json()["runs"] if x["run_id"] == "RUN-CLERK-3")
        self.assertEqual((row["review_status"], row["reviewed_by"], row["review_note"]), ("REJECTED", "AP Admin", "no"))

    def test_logout(self):
        c = _client(CLERK)
        self.assertEqual(c.get("/api/auth/me").status_code, 200)
        c.post("/api/auth/logout")
        self.assertEqual(c.get("/api/auth/me").status_code, 401)


USER_H = {"X-Portal": "user"}
ADMIN_H = {"X-Portal": "admin"}


class TestPortalsAndSignup(unittest.TestCase):
    def test_user_signup_creates_a_clerk_and_signs_in(self):
        c = _client()
        body = {"side": "user", "username": "newclerk1", "display_name": "New Clerk", "password": "password123"}
        r = c.post("/api/auth/signup", json=body)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["role"], "clerk")
        self.assertEqual(c.get("/api/auth/me", headers=USER_H).json()["username"], "newclerk1")
        self.assertEqual(c.get("/api/review-queue", headers=USER_H).status_code, 403)  # still just a user
        self.assertEqual(_client().post("/api/auth/signup", json=body).status_code, 409)  # username taken
        # an existing account can never be overwritten by signing up with its name
        self.assertEqual(_client().post("/api/auth/signup", json={**body, "username": "admin"}).status_code, 409)

    def test_signup_validation(self):
        c = _client()
        base = {"side": "user", "username": "okname", "display_name": "Ok Name", "password": "password123"}
        self.assertEqual(c.post("/api/auth/signup", json={**base, "password": "short"}).status_code, 422)
        self.assertEqual(c.post("/api/auth/signup", json={**base, "username": "bad name!"}).status_code, 422)

    def test_no_admin_signup_and_only_one_admin(self):
        base = {"side": "admin", "username": "newadmin1", "display_name": "New Admin", "password": "password123"}
        self.assertEqual(_client().post("/api/auth/signup", json=base).status_code, 403)
        self.assertIsNone(db.get_user("newadmin1"))
        # an extra admin slipped into the DB is removed on startup, and can't use the admin portal even before that
        rogue = _client()  # (starting the app already runs the cleanup, so add the rogue admin afterwards)
        db.upsert_user("rogue", "Rogue", "reviewer", auth.hash_password("password123"))
        self.assertEqual(rogue.post("/api/auth/login", json={"username": "rogue", "password": "password123"}).status_code, 200)
        self.assertEqual(rogue.get("/api/review-queue", headers=ADMIN_H).status_code, 401)
        auth.ensure_demo_users(db)
        self.assertIsNone(db.get_user("rogue"))
        with db.connect() as conn:
            admins = [r[0] for r in conn.execute("SELECT username FROM users WHERE role = 'reviewer'")]
        self.assertEqual(admins, ["admin"])

    def test_user_account_cannot_log_in_on_admin_portal(self):
        c = _client()
        r = c.post("/api/auth/login", json={"username": CLERK[0], "password": CLERK[1], "side": "admin"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(c.get("/api/auth/me", headers=ADMIN_H).status_code, 401)
        r = c.post("/api/auth/login", json={"username": REVIEWER[0], "password": REVIEWER[1], "side": "user"})
        self.assertEqual(r.status_code, 403)

    def test_user_cookie_is_useless_on_admin_portal(self):
        c = _client(CLERK)
        tok = c.cookies.get(auth.COOKIE_NAMES["user"])
        forged = TestClient(app)
        forged.cookies.set(auth.COOKIE_NAMES["admin"], tok)  # put a clerk token into the admin cookie slot
        self.assertEqual(forged.get("/api/auth/me", headers=ADMIN_H).status_code, 401)
        self.assertEqual(forged.get("/api/review-queue").status_code, 401)

    def test_two_portals_signed_in_independently(self):
        c = _client()
        self.assertEqual(c.post("/api/auth/login", json={"username": CLERK[0], "password": CLERK[1], "side": "user"}).status_code, 200)
        self.assertEqual(c.post("/api/auth/login", json={"username": REVIEWER[0], "password": REVIEWER[1], "side": "admin"}).status_code, 200)
        self.assertEqual(c.get("/api/auth/me", headers=USER_H).json()["role"], "clerk")
        self.assertEqual(c.get("/api/auth/me", headers=ADMIN_H).json()["role"], "reviewer")
        self.assertEqual(c.get("/api/dashboard", headers=USER_H).json()["scope"], "mine")
        self.assertEqual(c.get("/api/dashboard", headers=ADMIN_H).json()["scope"], "all")
        c.post("/api/auth/logout", headers=ADMIN_H)  # log out of the admin portal only
        self.assertEqual(c.get("/api/auth/me", headers=ADMIN_H).status_code, 401)
        self.assertEqual(c.get("/api/auth/me", headers=USER_H).status_code, 200)

    def test_csrf_state_changes_need_the_app_header(self):
        c = _client(REVIEWER)
        _held_run("RUN-CSRF-1", "clerk")
        bare = TestClient(app)
        bare.cookies.update(c.cookies)  # a forged cross-site request rides the victim's cookie, but has no custom header
        r = bare.post("/api/runs/RUN-CSRF-1/review", json={"action": "approve"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(db.get_run("RUN-CSRF-1")["review_status"], "PENDING")
        self.assertEqual(bare.get("/api/auth/me", headers=ADMIN_H).status_code, 200)  # reads are unaffected
        self.assertEqual(c.post("/api/runs/RUN-CSRF-1/review", json={"action": "approve"}, headers=ADMIN_H).status_code, 200)

    def test_https_cookie_flags(self):
        c = _client()
        r = c.post("/api/auth/login", json={"username": CLERK[0], "password": CLERK[1], "side": "user"},
                   headers={"X-Forwarded-Proto": "https"})
        cookie = r.headers["set-cookie"].lower()
        for flag in ("secure", "samesite=none", "partitioned", "httponly"):
            self.assertIn(flag, cookie)
        local = _client().post("/api/auth/login", json={"username": CLERK[0], "password": CLERK[1], "side": "user"})
        self.assertIn("samesite=lax", local.headers["set-cookie"].lower())
        self.assertNotIn("secure", local.headers["set-cookie"].lower())

    def test_review_cannot_happen_twice(self):
        _held_run("RUN-TWICE-1", "clerk")
        self.assertEqual(db.review_run("RUN-TWICE-1", "approve", "AP Admin", "")["review_status"], "APPROVED")
        with self.assertRaises(ValueError):
            db.review_run("RUN-TWICE-1", "approve", "AP Admin", "")

    def test_admin_hint_hidden_once_admin_password_changed(self):
        from app.config import settings
        old = settings.admin_password
        try:
            settings.admin_password = "a-private-password-for-the-public-site"
            accts = _client().get("/api/auth/config").json()["demo_accounts"]
            self.assertEqual([a["side"] for a in accts], ["user", "user"])  # user demos stay, admin hint is gone
        finally:
            settings.admin_password = old
            auth.ensure_demo_users(db)

    def test_demo_accounts_on_both_sides(self):
        accts = _client().get("/api/auth/config").json()["demo_accounts"]
        self.assertGreaterEqual(sum(a["side"] == "user" for a in accts), 2)
        self.assertEqual([a["username"] for a in accts if a["side"] == "admin"], ["admin"])


if __name__ == "__main__":
    unittest.main()
