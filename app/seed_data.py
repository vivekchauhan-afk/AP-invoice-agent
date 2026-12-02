"""Deterministic seed dataset for the procurement master and historical AP runs."""

import json
import re
from app.config import BusinessRulesConfig, settings
from app.database import LedgerDB


def normalize_invoice_id(inv_no: str | None) -> str:
    if not inv_no:
        return ""
    cleaned = re.sub(r"^(INV|INVOICE)[-_ ]*", "", inv_no.strip().upper())
    cleaned = re.sub(r"[-_ ]*(R|REV|COPY|DUP|V\d+)$", "", cleaned)
    return re.sub(r"[^A-Z0-9]", "", cleaned)


def seed_database(db: LedgerDB, reset: bool = False) -> None:
    """Populate vendors, purchase orders, and prior historical invoices."""
    with db.connect() as conn:
        existing = conn.execute("SELECT COUNT(*) AS cnt FROM vendors").fetchone()["cnt"]
        if existing > 0 and not reset:
            return

        if reset:
            conn.executescript(
                """
                DELETE FROM invoice_runs;
                DELETE FROM purchase_orders;
                DELETE FROM vendors;
                """
            )

        vendors = [
            (
                "VND-1001",
                "Apex Cloud Infrastructure Inc.",
                json.dumps(["Apex Cloud", "Apex Cloud Infra", "Apex Cloud Inc"]),
                "94-3829104",
                "APPROVED",
                "Net 30",
                "6120-Cloud Infrastructure",
                "billing@apexcloud.example.com",
                "Silicon Valley Commercial Bank",
                "8840192841",
            ),
            (
                "VND-1002",
                "Vanguard Precision Manufacturing LLC",
                json.dumps(["Vanguard Precision", "Vanguard Mfg", "Vanguard Precision Mfg"]),
                "82-4910283",
                "APPROVED",
                "Net 45",
                "5110-Hardware Components",
                "ar@vanguardprecision.example.com",
                "Lone Star National Bank",
                "5520193377",
            ),
            (
                "VND-1003",
                "Nordic Security Audits Ltd.",
                json.dumps(["Nordic Security", "Nordic Cyber Audits", "Nordic Security Ltd"]),
                "GB-99104821",
                "APPROVED",
                "Net 30",
                "6310-Security & Compliance",
                "invoices@nordicsec.example.com",
                "Barclays Corporate",
                "40518823",
            ),
            (
                "VND-1004",
                "Meridian Logistics & Freight Co.",
                json.dumps(["Meridian Freight", "Meridian Logistics", "Meridian Cold-Chain"]),
                "77-2104985",
                "APPROVED",
                "Net 30",
                "5240-Inbound Freight",
                "receivables@meridianfreight.example.com",
                "Pacific Western Bank",
                "7731904452",
            ),
            (
                "VND-1005",
                "Beacon Legal Advisory LLP",
                json.dumps(["Beacon Legal", "Beacon Advisory", "Beacon LLP"]),
                "65-8832019",
                "APPROVED",
                "Net 30",
                "6410-Legal & Advisory",
                "accounts@beaconlegal.example.com",
                "Boston Private Trust",
                "3309184720",
            ),
            (
                "VND-1006",
                "Cobalt Data Brokers Corp.",
                json.dumps(["Cobalt Data", "Cobalt Brokers"]),
                "31-7740192",
                "PENDING_ONBOARDING",
                "Net 30",
                "6250-External Data",
                "billing@cobaltdata.example.com",
                "",
                "",
            ),
        ]

        conn.executemany(
            """
            INSERT INTO vendors (
                vendor_id, legal_name, aliases_json, tax_id, approval_status,
                payment_terms, default_gl_account, contact_email, bank_name, bank_account
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            vendors,
        )

