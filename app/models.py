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


class VendorMatchResult(BaseModel):
    matched: bool
    vendor_id: Optional[str] = None
    canonical_name: Optional[str] = None
    approval_status: Literal["APPROVED", "PENDING_ONBOARDING", "SUSPENDED", "UNREGISTERED"] = "UNREGISTERED"
    match_method: Literal["exact_name", "alias_match", "tax_id_match", "fuzzy_match", "none"] = "none"
    confidence: float = 0.0
    tax_id_verified: bool = False
    payment_terms: Optional[str] = None
    bank_check: Literal["match", "mismatch", "not_on_invoice", "no_master_record"] = "not_on_invoice"
    notes: str = ""


class POCandidate(BaseModel):
    po_number: str
    vendor_id: str
    description: str
    score: float
    breakdown: dict[str, float] = Field(default_factory=dict)
    reasons: list[str] = Field(default_factory=list)


class POMatchResult(BaseModel):
    matched: bool
    po_number: Optional[str] = None
    match_method: Literal["explicit_po_lookup", "implied_scored_match", "ambiguous", "unmatched"] = "unmatched"
    confidence: float = 0.0
    rationale: str = ""
    po_data: Optional[dict[str, Any]] = None
    candidates: list[POCandidate] = Field(default_factory=list)


class RuleCheck(BaseModel):
    rule_id: str
    rule_name: str
    category: Literal[
        "guardrail", "grounding", "completeness", "vendor", "math", "duplicate", "po_match", "tolerance"
    ]
    status: CheckStatus
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


class MathVerification(BaseModel):
    passed: bool
    status: CheckStatus
    line_items_sum: Optional[float] = None
    computed_pre_tax: Optional[float] = None
    computed_tax: Optional[float] = None
    computed_total: Optional[float] = None
    stated_subtotal: Optional[float] = None
    stated_tax: Optional[float] = None
    stated_total: Optional[float] = None
    discrepancy_amount: Optional[float] = None
    notes: list[str] = Field(default_factory=list)


class DuplicateCheckResult(BaseModel):
    is_duplicate: bool
    is_suspected: bool = False  # near-duplicate: hold for a human, don't auto-reject
    match_tier: Optional[
        Literal["file_hash", "exact_invoice_id", "normalized_invoice_id", "content_fingerprint", "fuzzy_near_duplicate"]
    ] = None
    matched_run_id: Optional[str] = None
    matched_invoice_number: Optional[str] = None
    matched_date: Optional[str] = None
    matched_amount: Optional[float] = None
    similarity: Optional[float] = None
    reason: str = ""


class LLMExplanation(BaseModel):
    """Contract for the explanation LLM. It writes prose; it never decides."""

    executive_summary: str
    reasoning_bullets: list[str] = Field(default_factory=list)
    recommended_next_action: str
    communication_draft: Optional[dict[str, str]] = None


class FinalDecision(BaseModel):
    decision: DecisionCode
    decision_label: str
    severity: Literal["success", "warning", "danger"]
    reason_codes: list[str] = Field(default_factory=list)
    executive_summary: str
    reasoning_bullets: list[str] = Field(default_factory=list)
    recommended_next_action: str
    explanation_source: Literal["llm_verified", "template"] = "template"
    financial_summary: dict[str, Any] = Field(default_factory=dict)
    erp_voucher_payload: Optional[dict[str, Any]] = None
    communication_draft: Optional[dict[str, Any]] = None


class LLMCallTrace(BaseModel):
    stage: str
    model: str
    requested_model: str = ""
    reasoning_effort: str
    latency_ms: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    attempts: int = 1
    fallback_used: bool = False
    reasoning_text: Optional[str] = None
    raw_json: Optional[str] = None


class PipelineStageEvent(BaseModel):
    stage_index: int
    stage_key: str
    stage_title: str
    status: StageStatus
    duration_ms: Optional[int] = None
    summary: str = ""
    payload: Optional[dict[str, Any]] = None


class ReviewAction(BaseModel):
    action: Literal["approve", "reject"]
    # The reviewer's identity comes from the signed-in session, never from the request body.
    note: str = Field("", max_length=1000)
