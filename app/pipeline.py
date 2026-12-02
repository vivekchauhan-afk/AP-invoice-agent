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

FIELD_LABELS = {
    "vendor_name": "vendor name", "invoice_number": "invoice number", "po_number_explicit": "PO number",
    "vendor_tax_id": "tax ID", "remit_bank_account": "bank account", "invoice_date": "invoice date",
    "total_amount": "total", "subtotal": "subtotal", "tax_amount": "tax", "shipping_or_fees": "fees",
}


def _field_label(field: str) -> str:
    if field.startswith("line_"):
        num, _, attr = field.partition(".")
        return f"line {num.split('_')[1]} {attr.replace('_', ' ')}"
    return FIELD_LABELS.get(field, field.replace("_", " "))


_UNICODE_DASHES = str.maketrans({"‐": "-", "‑": "-", "‒": "-", "–": "-", "−": "-", " ": " "})


def _clean_llm_text(value: Any) -> Any:
    """Models often write IDs with typographic hyphens (INV‑VPM‑302 uses U+2011). Normalise them to plain ASCII so an
    emailed invoice number still matches the ERP when someone searches for it."""
    if isinstance(value, str):
        return value.translate(_UNICODE_DASHES)
    if isinstance(value, list):
        return [_clean_llm_text(v) for v in value]
    if isinstance(value, dict):
        return {k: _clean_llm_text(v) for k, v in value.items()}
    return value


def explanation_prose(expl: dict[str, Any]) -> str:
    """Everything the explanation model wrote, as plain text for the number fact-check.
    ensure_ascii=False matters: with the default, json.dumps turns '‑302' into the literal text '\\u2011302', and the
    checker then 'finds' a made-up number 2011302 and wrongly discards a correct explanation."""
    return " ".join([expl.get("executive_summary") or "", *(expl.get("reasoning_bullets") or []),
                     expl.get("recommended_next_action") or "",
                     json.dumps(expl.get("communication_draft") or {}, ensure_ascii=False)])


def _sse(event_type: str, data: dict[str, Any]) -> str:
    return f"event: {event_type}\ndata: {json.dumps(data, default=str)}\n\n"


def _stage(key: str, status: str, summary: str, duration_ms: Optional[int] = None,
           payload: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    return PipelineStageEvent(
        stage_index=STAGE_INDEX[key],
        stage_key=key,
        stage_title=dict(STAGES)[key],
        status=status,  # type: ignore[arg-type]
        duration_ms=duration_ms,
        summary=summary,
        payload=payload,
    ).model_dump()


def _status_of(checks: list[RuleCheck]) -> str:
    if any(c.status == "FAIL" for c in checks):
        return "failed"
    if any(c.status == "WARN" for c in checks):
        return "warning"
    return "passed"


def _template_explanation(
    code: str, label: str, reasons: list[str], extracted: ExtractedInvoice, vendor: VendorMatchResult,
    checks: list[RuleCheck], vendor_email: str, buyer_email: Optional[str],
) -> dict[str, Any]:
    """Deterministic fallback explanation (used if the LLM is unavailable or its numbers don't verify)."""
    who = vendor.canonical_name or extracted.vendor_name or "Unknown vendor"
    inv = extracted.invoice_number or "(no invoice #)"
    amt = f"{extracted.currency} {extracted.total_amount:,.2f}" if extracted.total_amount is not None else "an unknown amount"
    fails = [c for c in checks if c.status == "FAIL"]
    warns = [c for c in checks if c.status == "WARN"]
    lead = (fails or warns or [None])[0]
    summary = f"{who} invoice {inv} for {amt} — {label}."
    if reasons:
        summary += " Reasons: " + "; ".join(REASON_LABELS.get(r, r).lower() for r in reasons) + "."
    elif lead is None:
        summary += " Every control passed: vendor, bank details, math, PO balance, duplicates and guardrails."
    bullets = [f"{c.rule_name}: {c.summary}" for c in (fails + warns)][:6] or [
        f"{c.rule_name}: {c.summary}" for c in checks if c.status == "PASS"
    ][:5]
    next_action = {
        "AUTO_APPROVE": "Voucher is queued for the next payment batch; no action needed.",
        "APPROVE_WITH_NOTE": "Voucher is queued for payment; the audit note is attached for month-end review.",
        "HOLD_FOR_REVIEW": "The AP admin must check the flagged items in the Review queue and approve or reject before payment.",
        "REJECT_DUPLICATE": "Do not pay. Notify the vendor that this invoice was already received/paid.",
        "REJECT_INCOMPLETE": "Do not pay. Return the invoice to the vendor for correction and re-issue.",
    }[code]
    draft = None
    if code not in ("AUTO_APPROVE", "APPROVE_WITH_NOTE"):
        # Fraud signals go internally — never to a contact printed on a possibly-forged invoice.
        internal = any(r in reasons for r in ("BANK_DETAILS_CHANGED", "PROMPT_INJECTION", "HIDDEN_TEXT", "SYSTEM_ERROR"))
        if internal:
            to = AP_LEAD_EMAIL
        elif code == "HOLD_FOR_REVIEW":
            to = buyer_email or AP_LEAD_EMAIL
        else:
            to = vendor_email
        body_lines = [f"- {REASON_LABELS.get(r, r)}" for r in reasons]
        draft = {
            "recipient": to,
            "subject": f"{label}: {who} invoice {inv}",
            "body": (
                f"Hello,\n\nInvoice {inv} from {who} ({amt}) was not approved for payment:\n"
                + "\n".join(body_lines)
                + ("\n\n" + lead.summary if lead is not None else "")
                + "\n\nPlease review and advise.\n\nThanks,\nAccounts Payable"
            ),
        }
    return {
        "executive_summary": summary,
        "reasoning_bullets": bullets,
        "recommended_next_action": next_action,
        "communication_draft": draft,
    }


