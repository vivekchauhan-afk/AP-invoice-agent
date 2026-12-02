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


def _score_po(
    po: dict[str, Any],
    extracted: ExtractedInvoice,
    vendor: VendorMatchResult,
    doc_alnum: str,
    doc_lower: str,
) -> POCandidate:
    reasons: list[str] = []

    vendor_s = 1.0 if vendor.vendor_id and po["vendor_id"] == vendor.vendor_id else 0.0
    reasons.append("PO issued to this vendor" if vendor_s else f"PO issued to a different vendor ({po['vendor_id']})")

    clues_lower = " ".join(extracted.po_reference_clues + [li.description for li in extracted.line_items]).lower()
    code = alnum_upper(po.get("project_code") or "")
    code_hit = 1.0 if code and len(code) >= 6 and code in doc_alnum else 0.0
    buyer_hit = 0.6 if po.get("buyer_name") and token_overlap(po["buyer_name"], doc_lower) >= 0.99 else 0.0
    desc_hit = token_overlap(po.get("description", ""), clues_lower)
    reference_s = max(code_hit, buyer_hit, desc_hit)
    if code_hit:
        reasons.append(f"project code {po['project_code']} printed on invoice")
    elif buyer_hit:
        reasons.append(f"buyer {po['buyer_name']} named on invoice")
    elif desc_hit > 0.3:
        reasons.append(f"{desc_hit:.0%} of PO description words appear in invoice references")

    remaining = round(float(po["total_amount"]) - float(po.get("invoiced_to_date") or 0), 2)
    total = float(extracted.total_amount or 0)
    if remaining <= 0.01 or total <= 0:
        amount_s = 0.0
        reasons.append("PO has no remaining balance" if remaining <= 0.01 else "invoice total unknown")
    else:
        amount_s = max(0.0, 1.0 - abs(total - remaining) / remaining)
        if po.get("allow_split_billing") and total <= remaining:
            amount_s = max(amount_s, 0.7)
        reasons.append(f"invoice ${total:,.2f} vs remaining ${remaining:,.2f}")

    po_lines = " ".join(li.get("description", "") for li in po.get("line_items", [])).lower()
    inv_lines = [li.description for li in extracted.line_items if li.description]
    line_s = sum(token_overlap(d, po_lines) for d in inv_lines) / len(inv_lines) if inv_lines else 0.0

    breakdown = {"vendor": vendor_s, "reference": round(reference_s, 3), "amount": round(amount_s, 3), "line_items": round(line_s, 3)}
    score = sum(WEIGHTS[k] * v for k, v in breakdown.items())
    return POCandidate(
        po_number=po["po_number"],
        vendor_id=po["vendor_id"],
        description=po.get("description", ""),
        score=round(score, 3),
        breakdown=breakdown,
        reasons=reasons,
    )


