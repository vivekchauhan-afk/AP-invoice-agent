"""Deterministic, explainable PO matching.

Explicit PO printed → direct lookup (with format normalisation: 'PO 2026-412' ≈ 'PO-2026-0412' is NOT accepted,
only punctuation/case differences are).
No PO printed (implied) → every open PO is scored 0..1:

    score = 0.35·vendor  + 0.30·reference  + 0.20·amount  + 0.15·line_items

    vendor     PO belongs to the resolved vendor
    reference  project code printed on the invoice (1.0), buyer named (0.6), or description overlap with clues
    amount     closeness of invoice total to the PO's remaining balance (partial draws on split POs score 0.7)
    line_items token overlap between invoice line descriptions and PO line descriptions

Accept only if top score ≥ min_score AND it beats the runner-up by ≥ min_gap; otherwise the match is
'ambiguous' and a human picks from the top-3 shown in the UI. No LLM involved: same input → same answer.
"""

from __future__ import annotations

from typing import Any

from app.config import BusinessRulesConfig
from app.guardrails import alnum_upper, token_overlap
from app.models import DocumentIngestResult, ExtractedInvoice, POCandidate, POMatchResult, VendorMatchResult

WEIGHTS = {"vendor": 0.35, "reference": 0.30, "amount": 0.20, "line_items": 0.15}


