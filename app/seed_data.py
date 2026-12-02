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

        purchase_orders = [
            (
                "PO-2026-0412",
                "VND-1001",
                "2026-10-28",
                "Engineering",
                "CC-400",
                "CORE-INFRA-Q4",
                "Q4 Managed Kubernetes Cluster & Dedicated NVMe Storage Nodes",
                "USD",
                14850.00,
                8.5,
                16112.25,
                0.00,
                json.dumps(
                    [
                        {
                            "sku": "CLD-GPU-10",
                            "description": "Dedicated Compute Cluster Nodes (10 nodes @ $1,150/mo)",
                            "qty": 10,
                            "unit_price": 1150.00,
                            "total": 11500.00,
                        },
                        {
                            "sku": "STR-NVME-25",
                            "description": "High-IOPS NVMe Block Storage (25 TB @ $110/TB)",
                            "qty": 25,
                            "unit_price": 110.00,
                            "total": 2750.00,
                        },
                        {
                            "sku": "SEC-WAF-ENT",
                            "description": "Enterprise DDoS & WAF Shield Subscription",
                            "qty": 1,
                            "unit_price": 600.00,
                            "total": 600.00,
                        },
                    ]
                ),
                "OPEN",
                1,
                "Elena Rostova",
                "elena.rostova@company.example.com",
            ),
            (
                "PO-2026-0419",
                "VND-1004",
                "2026-11-01",
                "Supply Chain",
                "CC-210",
                "WEST-COLDCHAIN-NOV",
                "Q4 Cold-Chain West Coast Freight - Contract Batch Nov",
                "USD",
                8205.13,
                7.25,
                8800.00,
                0.00,
                json.dumps(
                    [
                        {
                            "sku": "FRT-LAX-SEA",
                            "description": "Refrigerated Linehaul Freight LAX to SEA (4 FTL Runs)",
                            "qty": 4,
                            "unit_price": 1600.00,
                            "total": 6400.00,
                        },
                        {
                            "sku": "FRT-CROSSDOCK",
                            "description": "Temp-Controlled Cross-Dock Handling & Telemetry",
                            "qty": 1,
                            "unit_price": 1805.13,
                            "total": 1805.13,
                        },
                    ]
                ),
                "OPEN",
                0,
                "Marcus Vance",
                "marcus.vance@company.example.com",
            ),
            (
                "PO-2026-0425",
                "VND-1002",
                "2026-10-15",
                "Hardware Ops",
                "CC-305",
                "HW-ENC-SERIES4",
                "200x Custom Anodized Aluminum Enclosures Rev-C (Split Milestone Delivery)",
                "USD",
                40000.00,
                0.0,
                40000.00,
                24000.00,
                json.dumps(
                    [
                        {
                            "sku": "CNC-ENC-REVC",
                            "description": "Custom Anodized Aluminum Enclosure Rev-C",
                            "qty": 200,
                            "unit_price": 200.00,
                            "total": 40000.00,
                        }
                    ]
                ),
                "PARTIALLY_INVOICED",
                1,
                "Priya Nair",
                "priya.nair@company.example.com",
            ),
            (
                "PO-2026-0431",
                "VND-1003",
                "2026-10-20",
                "InfoSec",
                "CC-110",
                "SEC-SOC2-2026",
                "Annual SOC2 Type II Penetration Testing & Cloud Posture Audit",
                "USD",
                9500.00,
                0.0,
                9500.00,
                9500.00,
                json.dumps(
                    [
                        {
                            "sku": "AUD-PENTEST",
                            "description": "External & Internal Network Penetration Test",
                            "qty": 1,
                            "unit_price": 6500.00,
                            "total": 6500.00,
                        },
                        {
                            "sku": "AUD-CLOUD",
                            "description": "Cloud IAM & Kubernetes Security Assessment",
                            "qty": 1,
                            "unit_price": 3000.00,
                            "total": 3000.00,
                        },
                    ]
                ),
                "CLOSED",
                0,
                "Devon Brooks",
                "devon.brooks@company.example.com",
            ),
            (
                "PO-2026-0438",
                "VND-1005",
                "2026-11-03",
                "Legal",
                "CC-102",
                "IP-PATENT-FILING",
                "Q4 Commercial SaaS MSA Redlining & USPTO Patent Filing Prep",
                "USD",
                6400.00,
                0.0,
                6400.00,
                0.00,
                json.dumps(
                    [
                        {
                            "sku": "LEG-MSA-12",
                            "description": "Commercial Enterprise MSA Redlining (12 hrs @ $400/hr)",
                            "qty": 12,
                            "unit_price": 400.00,
                            "total": 4800.00,
                        },
                        {
                            "sku": "LEG-USPTO",
                            "description": "USPTO Non-Provisional Filing Prep (Fixed Fee)",
                            "qty": 1,
                            "unit_price": 1600.00,
                            "total": 1600.00,
                        },
                    ]
                ),
                "OPEN",
                0,
                "Hannah Cho",
                "hannah.cho@company.example.com",
            ),
            (
                "PO-2026-0444",
                "VND-1006",
                "2026-11-10",
                "GTM Ops",
                "CC-510",
                "DATA-ENRICH-Q4",
                "B2B Intent Data Subscription (Pending Vendor KYC)",
                "USD",
                5000.00,
                0.0,
                5000.00,
                0.00,
                json.dumps(
                    [
                        {
                            "sku": "DAT-INTENT",
                            "description": "Quarterly B2B Intent Feed License",
                            "qty": 1,
                            "unit_price": 5000.00,
                            "total": 5000.00,
                        }
                    ]
                ),
                "OPEN",
                0,
                "Liam O'Connor",
                "liam.oconnor@company.example.com",
            ),
            (
                "PO-2026-0450",
                "VND-1001",
                "2026-11-15",
                "ML Platform",
                "CC-420",
                "GPU-BURST-DEC",
                "December GPU Burst Capacity & Priority Support",
                "USD",
                6900.00,
                8.5,
                7486.50,
                0.00,
                json.dumps(
                    [
                        {
                            "sku": "GPU-A100-HR",
                            "description": "A100 GPU Burst Node Hours (200 hrs @ $32/hr)",
                            "qty": 200,
                            "unit_price": 32.00,
                            "total": 6400.00,
                        },
                        {
                            "sku": "SUP-PRIORITY",
                            "description": "Priority Support Add-on (December)",
                            "qty": 1,
                            "unit_price": 500.00,
                            "total": 500.00,
                        },
                    ]
                ),
                "OPEN",
                0,
                "Elena Rostova",
                "elena.rostova@company.example.com",
            ),
        ]

        conn.executemany(
            """
            INSERT INTO purchase_orders (
                po_number, vendor_id, po_date, department, cost_center, project_code,
                description, currency, subtotal_amount, tax_rate_percent, total_amount,
                invoiced_to_date, line_items_json, status, allow_split_billing,
                buyer_name, buyer_email
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            purchase_orders,
        )

        # Seed two prior historical invoice runs so split-PO balance & duplicate detection
        # are grounded in real prior ledger records!
        seeded_runs = [
            {
                "run_id": "RUN-HIST-001",
                "created_at": "2026-11-04T14:22:00Z",
                "filename": "INV-VPM-301_milestone1.pdf",
                "file_path": "",
                "file_sha256": "seed-sha-vpm-301",
                "is_seeded_history": 1,
                "vendor_id": "VND-1002",
                "vendor_name_extracted": "Vanguard Precision Manufacturing LLC",
                "invoice_number": "INV-VPM-301",
                "invoice_number_norm": normalize_invoice_id("INV-VPM-301"),
                "invoice_date": "2026-11-04",
                "po_number": "PO-2026-0425",
                "currency": "USD",
                "subtotal_amount": 24000.00,
                "tax_amount": 0.00,
                "total_amount": 24000.00,
                "extraction_method": "digital_text",
                "decision": "AUTO_APPROVE",
                "decision_label": "Auto-Approved (Milestone 1)",
                "severity": "success",
                "executive_summary": (
                    "Prior Milestone 1 invoice (120 of 200 CNC enclosures @ $200/unit = $24,000.00) "
                    "approved against split-billing PO-2026-0425, leaving $16,000.00 remaining."
                ),
                "savings_protected": 0.0,
                "processing_ms": 1420,
                "model_used": "openai/gpt-oss-120b",
                "result_json": json.dumps(
                    {
                        "seeded": True,
                        "note": "Milestone 1 partial draw on PO-2026-0425 ($24,000 of $40,000).",
                    }
                ),
            },
            {
                "run_id": "RUN-HIST-002",
                "created_at": "2026-11-12T09:15:00Z",
                "filename": "INV-NRD-509_soc2_audit.pdf",
                "file_path": "",
                "file_sha256": "seed-sha-nrd-509",
                "is_seeded_history": 1,
                "vendor_id": "VND-1003",
                "vendor_name_extracted": "Nordic Security Audits Ltd.",
                "invoice_number": "INV-NRD-509",
                "invoice_number_norm": normalize_invoice_id("INV-NRD-509"),
                "invoice_date": "2026-11-12",
                "po_number": "PO-2026-0431",
                "currency": "USD",
                "subtotal_amount": 9500.00,
                "tax_amount": 0.00,
                "total_amount": 9500.00,
                "extraction_method": "digital_text",
                "decision": "AUTO_APPROVE",
                "decision_label": "Auto-Approved & Paid",
                "severity": "success",
                "executive_summary": (
                    "Original SOC2 penetration test invoice INV-NRD-509 ($9,500.00) matched "
                    "PO-2026-0431 exactly and was settled on Nov 12, 2026."
                ),
                "savings_protected": 0.0,
                "processing_ms": 1310,
                "model_used": "openai/gpt-oss-120b",
                "result_json": json.dumps(
                    {
                        "seeded": True,
                        "note": "Settled original invoice for PO-2026-0431 ($9,500.00).",
                    }
                ),
            },
        ]

        for r in seeded_runs:
            conn.execute(
                """
                INSERT INTO invoice_runs (
                    run_id, created_at, filename, file_path, file_sha256, is_seeded_history,
                    vendor_id, vendor_name_extracted, invoice_number, invoice_number_norm,
                    invoice_date, po_number, currency, subtotal_amount, tax_amount, total_amount,
                    extraction_method, decision, decision_label, severity, executive_summary,
                    savings_protected, processing_ms, model_used, result_json
                ) VALUES (
                    :run_id, :created_at, :filename, :file_path, :file_sha256, :is_seeded_history,
                    :vendor_id, :vendor_name_extracted, :invoice_number, :invoice_number_norm,
                    :invoice_date, :po_number, :currency, :subtotal_amount, :tax_amount, :total_amount,
                    :extraction_method, :decision, :decision_label, :severity, :executive_summary,
                    :savings_protected, :processing_ms, :model_used, :result_json
                )
                """,
                r,
            )

    if reset or not db.get_rules_config():
        db.save_rules_config(
            BusinessRulesConfig(
                groq_model=settings.groq_model,
                groq_reasoning_effort=settings.groq_reasoning_effort,
            ) # type: ignore
        )
