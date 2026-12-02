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


def match_purchase_order(
    extracted: ExtractedInvoice,
    vendor: VendorMatchResult,
    doc: DocumentIngestResult,
    purchase_orders: list[dict[str, Any]],
    get_po,
    rules: BusinessRulesConfig,
) -> POMatchResult:
    # 1) Explicit PO → direct lookup (case/punctuation-insensitive)
    if extracted.po_number_explicit:
        po = get_po(extracted.po_number_explicit)
        if not po:
            key = alnum_upper(extracted.po_number_explicit)
            po = next((p for p in purchase_orders if alnum_upper(p["po_number"]) == key), None)
        if po:
            return POMatchResult(
                matched=True,
                po_number=po["po_number"],
                match_method="explicit_po_lookup",
                confidence=1.0,
                rationale=f"Direct lookup of PO reference '{extracted.po_number_explicit}' printed on the invoice.",
                po_data=po,
            )

    # 2) Implied PO → deterministic weighted scoring
    source = f"{doc.raw_text}\n{doc.tables_text}"
    doc_alnum = alnum_upper(source)
    doc_lower = source.lower()
    cands = sorted(
        (_score_po(po, extracted, vendor, doc_alnum, doc_lower) for po in purchase_orders),
        key=lambda c: c.score,
        reverse=True,
    )
    top3 = cands[:3]

    if extracted.po_number_explicit:
        return POMatchResult(
            matched=False,
            match_method="unmatched",
            rationale=(
                f"PO '{extracted.po_number_explicit}' printed on the invoice does not exist in the procurement system. "
                "Closest candidates shown for the reviewer."
            ),
            candidates=top3,
        )
    if not rules.allow_implied_po_matching:
        return POMatchResult(matched=False, match_method="unmatched", rationale="No PO printed and implied matching is disabled by policy.", candidates=top3)
    if not cands:
        return POMatchResult(matched=False, match_method="unmatched", rationale="No purchase orders on file.")

    best = cands[0]
    runner = cands[1].score if len(cands) > 1 else 0.0
    gap = round(best.score - runner, 3)
    if best.score >= rules.po_match_min_score and gap >= rules.po_match_min_gap:
        return POMatchResult(
            matched=True,
            po_number=best.po_number,
            match_method="implied_scored_match",
            confidence=best.score,
            rationale=(
                f"No PO printed. {best.po_number} scored {best.score:.2f} (runner-up {runner:.2f}, gap {gap:.2f}): "
                + "; ".join(best.reasons) + "."
            ),
            po_data=get_po(best.po_number),
            candidates=top3,
        )
    if best.score >= 0.45:
        return POMatchResult(
            matched=False,
            match_method="ambiguous",
            confidence=best.score,
            rationale=(
                f"No PO printed and no single PO is a clear match (best {best.po_number} {best.score:.2f}, "
                f"gap {gap:.2f} < {rules.po_match_min_gap:.2f} required). A reviewer must choose."
            ),
            candidates=top3,
        )
    return POMatchResult(
        matched=False,
        match_method="unmatched",
        confidence=best.score,
        rationale=f"No PO printed and no open PO scored above 0.45 (best {best.po_number} {best.score:.2f}).",
        candidates=top3,
    )
