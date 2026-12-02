"""Pydantic data contracts across the invoice processing pipeline."""

import re
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator

StageStatus = Literal["running", "passed", "warning", "failed", "skipped"]
CheckStatus = Literal["PASS", "WARN", "FAIL"]
DecisionCode = Literal[
    "AUTO_APPROVE",
    "APPROVE_WITH_NOTE",
    "HOLD_FOR_REVIEW",
    "REJECT_DUPLICATE",
    "REJECT_INCOMPLETE",
]


class DocumentIngestResult(BaseModel):
    filename: str
    file_path: str
    file_sha256: str
    page_count: int
    extraction_method: Literal["digital_text", "ocr_scanned", "hybrid_ocr"]
    raw_text: str
    tables_text: str = ""
    digital_char_count: int = 0
    ocr_char_count: int = 0
    ocr_confidence: Optional[float] = None
    ocr_pages_processed: int = 0
    hidden_text: str = ""  # text a human cannot see (tiny / near-white) — a classic injection carrier
    page_preview_urls: list[str] = Field(default_factory=list)
    ingest_notes: list[str] = Field(default_factory=list)


_CURRENCY_ALIASES = {"$": "USD", "US$": "USD", "USD$": "USD", "€": "EUR", "EURO": "EUR", "£": "GBP",
                     "₹": "INR", "RS": "INR", "RS.": "INR", "INR₹": "INR", "¥": "JPY"}


def _to_number(v: Any) -> Any:
    """LLMs in JSON mode sometimes return '1,234.50', '$1,234.50' or '(50.00)'. Coerce; leave junk for Pydantic."""
    if v is None or isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        t = v.strip()
        if t == "" or t.lower() in {"null", "none", "n/a", "na", "-", "tbd"}:
            return None
        neg = t.startswith("(") and t.endswith(")")
        t = re.sub(r"[^\d.\-]", "", t)
        try:
            f = float(t)
        except ValueError:
            return v
        return -abs(f) if neg else f
    return v


class ExtractedLineItem(BaseModel):
    description: str = ""
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    line_total: Optional[float] = None
    is_bundled: bool = False
    tax_included_in_line: bool = False

    @field_validator("quantity", "unit_price", "line_total", mode="before")
    @classmethod
    def _nums(cls, v: Any) -> Any:  # "$1,234.50" / "(50.00)" from the LLM → numbers
        return _to_number(v)


class ExtractedInvoice(BaseModel):
    """Contract the LLM output must satisfy. A ValidationError here never crashes the run —
    it becomes a HOLD_FOR_REVIEW decision."""

    document_type: Literal["invoice", "credit_note", "purchase_order", "receipt", "quote", "other"] = "invoice"
    vendor_name: Optional[str] = None
    vendor_tax_id: Optional[str] = None
    vendor_address: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    due_date: Optional[str] = None
    currency: str = "USD"
    po_number_explicit: Optional[str] = None
    po_reference_clues: list[str] = Field(default_factory=list)
    line_items: list[ExtractedLineItem] = Field(default_factory=list)
    subtotal: Optional[float] = None
    tax_amount: Optional[float] = None
    tax_rate_percent: Optional[float] = None
    tax_treatment: Literal["separated", "embedded", "exempt_or_zero", "unclear"] = "unclear"
    shipping_or_fees: Optional[float] = None
    total_amount: Optional[float] = None
    payment_terms: Optional[str] = None
    remit_bank_name: Optional[str] = None
    remit_bank_account: Optional[str] = None
    missing_critical_fields: list[str] = Field(default_factory=list)
    extraction_notes: list[str] = Field(default_factory=list)
    extraction_confidence: float = 0.0

    @field_validator("currency", mode="before")
    @classmethod
    def _currency(cls, v: Any) -> str:
        v = (str(v or "USD")).strip().upper()
        v = _CURRENCY_ALIASES.get(v, v)
        return v if re.fullmatch(r"[A-Z]{3}", v) else "USD"

    @field_validator("subtotal", "tax_amount", "tax_rate_percent", "shipping_or_fees", "total_amount", mode="before")
    @classmethod
    def _numbers(cls, v: Any) -> Any:
        return _to_number(v)

    @field_validator("document_type", mode="before")
    @classmethod
    def _doctype(cls, v: Any) -> str:
        v = str(v or "invoice").strip().lower().replace(" ", "_").replace("-", "_")
        allowed = {"invoice", "credit_note", "purchase_order", "receipt", "quote", "other"}
        return v if v in allowed else "other"

    @field_validator("extraction_confidence", mode="before")
    @classmethod
    def _conf(cls, v: Any) -> float:
        try:
            f = float(v)
        except (TypeError, ValueError):
            return 0.0
        if f > 1.0:  # some models answer 0-100
            f = f / 100.0
        return max(0.0, min(1.0, f))


class GroundingCheck(BaseModel):
    """Did a value the LLM extracted actually appear in the PDF? (Anti-hallucination gate.)"""

    field: str
    value: Any
    status: Literal["verified", "not_found", "normalized", "skipped"]
    critical: bool = False
    evidence: Optional[str] = None
    note: str = ""


class InjectionFinding(BaseModel):
    layer: Literal["regex", "hidden_text", "llm_classifier"]
    snippet: str
    rule: str


class GuardrailReport(BaseModel):
    file_checks: list[dict[str, Any]] = Field(default_factory=list)
    injection_detected: bool = False
    injection_findings: list[InjectionFinding] = Field(default_factory=list)
    classifier_status: Literal["clean", "flagged", "skipped", "error", "disabled"] = "skipped"
    classifier_rationale: str = ""
    hidden_text_present: bool = False


