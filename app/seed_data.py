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


