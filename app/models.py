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


