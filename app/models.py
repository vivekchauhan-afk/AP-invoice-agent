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


