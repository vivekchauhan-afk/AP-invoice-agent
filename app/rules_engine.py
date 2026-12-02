"""Deterministic financial validation, duplicate detection, PO reconciliation, and rule engine."""

from datetime import datetime
from difflib import SequenceMatcher
import re
from typing import Any, Optional

from app.config import BusinessRulesConfig
from app.models import (
    DocumentIngestResult,
    DuplicateCheckResult,
    ExtractedInvoice,
    MathVerification,
    POMatchResult,
    RuleCheck,
    VendorMatchResult,
)
from app.seed_data import normalize_invoice_id


def _clean_name(value: Optional[str]) -> str:
    if not value:
        return ""
    s = value.lower().strip()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\b(inc|llc|ltd|llp|corp|co|company|limited|incorporated)\b", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _clean_tax_id(value: Optional[str]) -> str:
    if not value:
        return ""
    return re.sub(r"[^A-Z0-9]", "", value.upper())


