"""End-to-end streaming invoice pipeline: PDF in → reasoned decision out, every stage visible.

    1 intake      File validation guardrail (signature, size, pages, encryption, SHA-256)
    2 ingest      Text layer or OCR (deskew + RapidOCR), tables, hidden-text scan, page previews
    3 guard       Prompt-injection guardrail (regex + hidden text + gpt-oss-safeguard classifier)
    4 extract     GPT-OSS-120B structured extraction (strict schema, 429 → 20B fallback)
    5 grounding   Pydantic contract + every key value traced back to the PDF text
    6 vendor      Vendor master match + remit-to bank account fraud check
    7 math        Mandatory fields + deterministic arithmetic (never LLM math)
    8 po_match    Explicit lookup or deterministic implied-PO scoring + balance/tolerance
    9 duplicate   5-tier duplicate detection against the full ledger
   10 decision    Ordered rules → decision + reason codes; LLM writes the explanation (numbers verified)
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import time
import uuid
from pathlib import Path
from typing import Any, Generator, Optional

from app.config import BusinessRulesConfig
from app.database import LedgerDB, utc_now_iso
from app.groq_client import GroqInvoiceLLM, LLMOutputError
from app.guardrails import (
    ground_invoice,
    invoice_signals,
    mask_account,
    scan_for_injection,
    unverified_numbers,
    validate_pdf_file,
)
from app.models import (
    DocumentIngestResult,
    DuplicateCheckResult,
    ExtractedInvoice,
    FinalDecision,
    GuardrailReport,
    InjectionFinding,
    LLMCallTrace,
    MathVerification,
    POMatchResult,
    PipelineStageEvent,
    RuleCheck,
    VendorMatchResult,
)
from app.pdf_extractor import extract_pdf_document
from app.po_matcher import match_purchase_order
from app.rules_engine import (
    REASON_LABELS,
    check_bank_details,
    check_duplicates,
    decide,
    evaluate_po_and_tolerance,
    resolve_vendor,
    verify_completeness_and_math,
)
from app.seed_data import normalize_invoice_id

# Plain-English stage names — the audience is an AP manager, not an engineer.
STAGES = [
    ("intake", "Check the file"),
    ("ingest", "Read the document"),
    ("guard", "Scan for hidden instructions"),
    ("extract", "AI reads the invoice"),
    ("grounding", "Verify the AI's reading"),
    ("vendor", "Check vendor & bank details"),
    ("math", "Check fields & totals"),
    ("po_match", "Match the purchase order"),
    ("duplicate", "Check for duplicates"),
    ("decision", "Decide & explain"),
]
STAGE_INDEX = {k: i for i, (k, _) in enumerate(STAGES, 1)}

AP_LEAD_EMAIL = "ap-lead@company.example.com"

