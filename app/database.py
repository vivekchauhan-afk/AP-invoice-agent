"""SQLite persistence layer for vendors, purchase orders, invoice runs, and settings."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator, Optional

from app.config import BusinessRulesConfig, settings


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class LedgerDB:
    """Thread-safe SQLite helper for the AP procurement & run ledger."""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or settings.db_full_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Generator[sqlite3.Connection, None, None]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS vendors (
                    vendor_id TEXT PRIMARY KEY,
                    legal_name TEXT NOT NULL,
                    aliases_json TEXT NOT NULL DEFAULT '[]',
                    tax_id TEXT NOT NULL DEFAULT '',
                    approval_status TEXT NOT NULL DEFAULT 'APPROVED',
                    payment_terms TEXT NOT NULL DEFAULT 'Net 30',
                    default_gl_account TEXT NOT NULL DEFAULT '6000-General Expense',
                    contact_email TEXT NOT NULL DEFAULT '',
                    bank_name TEXT NOT NULL DEFAULT '',
                    bank_account TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS purchase_orders (
                    po_number TEXT PRIMARY KEY,
                    vendor_id TEXT NOT NULL,
                    po_date TEXT NOT NULL,
                    department TEXT NOT NULL,
                    cost_center TEXT NOT NULL,
                    project_code TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'USD',
                    subtotal_amount REAL NOT NULL,
                    tax_rate_percent REAL NOT NULL DEFAULT 0.0,
                    total_amount REAL NOT NULL,
                    invoiced_to_date REAL NOT NULL DEFAULT 0.0,
                    line_items_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'OPEN',
                    allow_split_billing INTEGER NOT NULL DEFAULT 1,
                    buyer_name TEXT NOT NULL DEFAULT '',
                    buyer_email TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY (vendor_id) REFERENCES vendors(vendor_id)
                );

                CREATE TABLE IF NOT EXISTS invoice_runs (
                    run_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    file_path TEXT NOT NULL DEFAULT '',
                    file_sha256 TEXT NOT NULL DEFAULT '',
                    is_seeded_history INTEGER NOT NULL DEFAULT 0,
                    vendor_id TEXT,
                    vendor_name_extracted TEXT,
                    invoice_number TEXT,
                    invoice_number_norm TEXT,
                    invoice_date TEXT,
                    po_number TEXT,
                    currency TEXT DEFAULT 'USD',
                    subtotal_amount REAL,
                    tax_amount REAL,
                    total_amount REAL,
                    extraction_method TEXT DEFAULT 'digital_text',
                    decision TEXT NOT NULL,
                    decision_label TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    executive_summary TEXT NOT NULL DEFAULT '',
                    savings_protected REAL NOT NULL DEFAULT 0.0,
                    processing_ms INTEGER NOT NULL DEFAULT 0,
                    model_used TEXT NOT NULL DEFAULT '',
                    reason_codes_json TEXT NOT NULL DEFAULT '[]',
                    review_status TEXT NOT NULL DEFAULT 'NOT_REQUIRED',
                    reviewed_by TEXT,
                    review_note TEXT,
                    reviewed_at TEXT,
                    result_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS app_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    config_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('clerk', 'reviewer')),
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

        self._migrate()

    # Columns added after v1 — an older ap_ledger.db is upgraded in place instead of crashing.
    _MIGRATIONS = {
        "vendors": {"bank_name": "TEXT NOT NULL DEFAULT ''", "bank_account": "TEXT NOT NULL DEFAULT ''"},
        "invoice_runs": {
            "reason_codes_json": "TEXT NOT NULL DEFAULT '[]'",
            "review_status": "TEXT NOT NULL DEFAULT 'NOT_REQUIRED'",
            "reviewed_by": "TEXT",
            "review_note": "TEXT",
            "reviewed_at": "TEXT",
            "submitted_by": "TEXT",
        },
    }

    # ── users ─────────────────────────────────────────────────────────────────────
    def get_user(self, username: str) -> Optional[dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username.strip().lower(),)).fetchone()
            return dict(row) if row else None

    def upsert_user(self, username: str, display_name: str, role: str, password_hash: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO users (username, display_name, role, password_hash, created_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(username) DO UPDATE SET display_name = excluded.display_name, role = excluded.role, "
                "password_hash = excluded.password_hash",
                (username.strip().lower(), display_name, role, password_hash, utc_now_iso()),
            )

    def create_user(self, username: str, display_name: str, role: str, password_hash: str) -> bool:
        """Insert a new account. Returns False if the username is already taken (never overwrites)."""
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO users (username, display_name, role, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                (username.strip().lower(), display_name, role, password_hash, utc_now_iso()),
            )
            return cur.rowcount == 1

    def delete_reviewers_except(self, username: str) -> int:
        """Enforce the single-admin rule: drop any other admin (reviewer) account. Their past review records stay."""
        with self.connect() as conn:
            return conn.execute("DELETE FROM users WHERE role = 'reviewer' AND username <> ?",
                                (username.strip().lower(),)).rowcount

    def _migrate(self) -> None:
        with self.connect() as conn:
            for table, cols in self._MIGRATIONS.items():
                existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
                for col, ddl in cols.items():
                    if col not in existing:
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")

    def get_rules_config(self) -> BusinessRulesConfig:
        with self.connect() as conn:
            row = conn.execute("SELECT config_json FROM app_settings WHERE id = 1").fetchone()
            if row:
                data = json.loads(row["config_json"])
                return BusinessRulesConfig(**data)
            default_cfg = BusinessRulesConfig(
                groq_model=settings.groq_model,
                groq_reasoning_effort=settings.groq_reasoning_effort,
            )
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (id, config_json) VALUES (1, ?)",
                (default_cfg.model_dump_json(),),
            )
            return default_cfg

    def save_rules_config(self, cfg: BusinessRulesConfig) -> BusinessRulesConfig:
        with self.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (id, config_json) VALUES (1, ?)",
                (cfg.model_dump_json(),),
            )
        return cfg

    def list_vendors(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM vendors ORDER BY vendor_id").fetchall()
            out = []
            for r in rows:
                item = dict(r)
                item["aliases"] = json.loads(item.pop("aliases_json", "[]"))
                out.append(item)
            return out

    def list_purchase_orders(self, vendor_id: Optional[str] = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            query = """
                SELECT p.*, v.legal_name AS vendor_name, v.approval_status AS vendor_status,
                       v.default_gl_account AS gl_account
                FROM purchase_orders p
                JOIN vendors v ON p.vendor_id = v.vendor_id
            """
            params: tuple[Any, ...] = ()
            if vendor_id:
                query += " WHERE p.vendor_id = ?"
                params = (vendor_id,)
            query += " ORDER BY p.po_number"
            rows = conn.execute(query, params).fetchall()
            out = []
            for r in rows:
                item = dict(r)
                item["line_items"] = json.loads(item.pop("line_items_json", "[]"))
                item["remaining_balance"] = round(item["total_amount"] - item["invoiced_to_date"], 2)
                item["allow_split_billing"] = bool(item["allow_split_billing"])
                out.append(item)
            return out

    def get_purchase_order(self, po_number: str) -> Optional[dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT p.*, v.legal_name AS vendor_name, v.approval_status AS vendor_status,
                       v.default_gl_account AS gl_account
                FROM purchase_orders p
                JOIN vendors v ON p.vendor_id = v.vendor_id
                WHERE UPPER(p.po_number) = UPPER(?)
                """,
                (po_number.strip(),),
            ).fetchone()
            if not row:
                return None
            item = dict(row)
            item["line_items"] = json.loads(item.pop("line_items_json", "[]"))
            item["remaining_balance"] = round(item["total_amount"] - item["invoiced_to_date"], 2)
            item["allow_split_billing"] = bool(item["allow_split_billing"])
            return item

    def record_po_draw(self, po_number: str, amount: float) -> None:
        """Increment invoiced_to_date and update PO status after an approved invoice."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT total_amount, invoiced_to_date FROM purchase_orders WHERE po_number = ?",
                (po_number,),
            ).fetchone()
            if not row:
                return
            new_invoiced = round(float(row["invoiced_to_date"]) + float(amount), 2)
            total = float(row["total_amount"])
            if new_invoiced >= total * 0.99:
                new_status = "CLOSED"
            elif new_invoiced > 0:
                new_status = "PARTIALLY_INVOICED"
            else:
                new_status = "OPEN"
            conn.execute(
                "UPDATE purchase_orders SET invoiced_to_date = ?, status = ? WHERE po_number = ?",
                (new_invoiced, new_status, po_number),
            )

    def list_runs(
        self, include_seeded: bool = True, include_result: bool = False, submitted_by: Optional[str] = None
    ) -> list[dict[str, Any]]:
        """submitted_by limits the list to one user's own invoices (the clerk's dashboard)."""
        with self.connect() as conn:
            where, params = [], []
            if not include_seeded:
                where.append("is_seeded_history = 0")
            if submitted_by is not None:
                where.append("submitted_by = ?")
                params.append(submitted_by)
            sql = "SELECT * FROM invoice_runs" + (" WHERE " + " AND ".join(where) if where else "")
            sql += " ORDER BY created_at DESC, run_id DESC"
            rows = conn.execute(sql, params).fetchall()
            out = []
            for r in rows:
                item = dict(r)
                item["is_seeded_history"] = bool(item["is_seeded_history"])
                item["reason_codes"] = json.loads(item.pop("reason_codes_json", "[]") or "[]")
                result = json.loads(item.pop("result_json", "{}"))
                item["result"] = result if include_result else None
                out.append(item)
            return out

    def get_run(self, run_id: str) -> Optional[dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM invoice_runs WHERE run_id = ?", (run_id,)).fetchone()
            if not row:
                return None
            item = dict(row)
            item["is_seeded_history"] = bool(item["is_seeded_history"])
            item["reason_codes"] = json.loads(item.pop("reason_codes_json", "[]") or "[]")
            item["result"] = json.loads(item.pop("result_json", "{}"))
            return item

    def find_active_invoices_for_duplicate_check(self) -> list[dict[str, Any]]:
        """Return prior approved/held/existing invoices eligible for duplicate detection."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT run_id, created_at, filename, file_sha256, vendor_id, vendor_name_extracted,
                       invoice_number, invoice_number_norm, invoice_date, po_number,
                       total_amount, decision, decision_label
                FROM invoice_runs
                WHERE decision IN ('AUTO_APPROVE', 'APPROVE_WITH_NOTE', 'HOLD_FOR_REVIEW')
                  AND COALESCE(review_status, '') <> 'REJECTED'
                  -- an invoice the admin rejected was never accepted, so the vendor's corrected re-send of the
                  -- same invoice number must not be blocked as a "duplicate" of it
                ORDER BY created_at DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def save_run(self, record: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO invoice_runs (
                    run_id, created_at, filename, file_path, file_sha256, is_seeded_history,
                    vendor_id, vendor_name_extracted, invoice_number, invoice_number_norm,
                    invoice_date, po_number, currency, subtotal_amount, tax_amount, total_amount,
                    extraction_method, decision, decision_label, severity, executive_summary,
                    savings_protected, processing_ms, model_used, reason_codes_json, review_status,
                    submitted_by, result_json
                ) VALUES (
                    :run_id, :created_at, :filename, :file_path, :file_sha256, :is_seeded_history,
                    :vendor_id, :vendor_name_extracted, :invoice_number, :invoice_number_norm,
                    :invoice_date, :po_number, :currency, :subtotal_amount, :tax_amount, :total_amount,
                    :extraction_method, :decision, :decision_label, :severity, :executive_summary,
                    :savings_protected, :processing_ms, :model_used, :reason_codes_json, :review_status,
                    :submitted_by, :result_json
                )
                """,
                {"reason_codes_json": "[]", "review_status": "NOT_REQUIRED", "submitted_by": None, **record},
            )

    def review_run(self, run_id: str, action: str, reviewer: str, note: str) -> Optional[dict[str, Any]]:
        """Human-in-the-loop resolution of a HOLD. Approving draws down the PO balance."""
        run = self.get_run(run_id)
        if not run:
            return None
        if run["decision"] != "HOLD_FOR_REVIEW" or run["review_status"] != "PENDING":
            raise ValueError(f"Run {run_id} is not awaiting review (status {run['review_status']}).")
        status = "APPROVED" if action == "approve" else "REJECTED"
        with self.connect() as conn:
            # "AND review_status = 'PENDING'" makes this atomic: a double-click or two tabs can't both succeed
            # (which would draw the PO balance down twice).
            updated = conn.execute(
                "UPDATE invoice_runs SET review_status = ?, reviewed_by = ?, review_note = ?, reviewed_at = ? "
                "WHERE run_id = ? AND review_status = 'PENDING'",
                (status, reviewer, note, utc_now_iso(), run_id),
            ).rowcount
        if not updated:
            raise ValueError(f"Run {run_id} was already reviewed.")
        if status == "APPROVED" and run.get("po_number") and run.get("total_amount"):
            self.record_po_draw(run["po_number"], float(run["total_amount"]))
        return self.get_run(run_id)

    def get_dashboard_metrics(self, submitted_by: Optional[str] = None) -> dict[str, Any]:
        runs = self.list_runs(include_seeded=False, submitted_by=submitted_by)
        total = len(runs)
        by_decision: dict[str, int] = {}
        by_reason: dict[str, int] = {}
        by_method: dict[str, int] = {}
        for r in runs:
            by_decision[r["decision"]] = by_decision.get(r["decision"], 0) + 1
            by_method[r["extraction_method"] or "unknown"] = by_method.get(r["extraction_method"] or "unknown", 0) + 1
            for code in r.get("reason_codes") or []:
                by_reason[code] = by_reason.get(code, 0) + 1
        approved = by_decision.get("AUTO_APPROVE", 0) + by_decision.get("APPROVE_WITH_NOTE", 0)
        held = by_decision.get("HOLD_FOR_REVIEW", 0)
        admin_approved = sum(1 for r in runs if r["review_status"] == "APPROVED")
        admin_rejected = sum(1 for r in runs if r["review_status"] == "REJECTED")
        # final outcome: rejected by the system OR by the admin after review
        rejected = by_decision.get("REJECT_DUPLICATE", 0) + by_decision.get("REJECT_INCOMPLETE", 0) + admin_rejected
        pending = sum(1 for r in runs if r["review_status"] == "PENDING")
        # money stopped = held/rejected amounts, minus any held invoice the admin then approved (it was paid)
        protected = sum(float(r.get("savings_protected") or 0) for r in runs if r["review_status"] != "APPROVED")
        return {
            "total_runs": total,
            "approved_count": approved,
            "auto_approved_count": by_decision.get("AUTO_APPROVE", 0),
            "held_count": held,
            "pending_review_count": pending,
            "rejected_count": rejected,
            "admin_approved_count": admin_approved,
            "admin_rejected_count": admin_rejected,
            "straight_through_rate": round(approved / total * 100, 1) if total else 0.0,
            "savings_protected": round(protected, 2),
            "total_value_processed": round(sum(float(r.get("total_amount") or 0) for r in runs), 2),
            "avg_processing_ms": round(sum(int(r.get("processing_ms") or 0) for r in runs) / total) if total else 0,
            "by_decision": by_decision,
            "by_reason": dict(sorted(by_reason.items(), key=lambda kv: -kv[1])),
            "by_method": by_method,
        }
