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


def resolve_vendor(
    extracted: ExtractedInvoice,
    vendors: list[dict[str, Any]],
    require_approved_vendor: bool = True,
) -> tuple[VendorMatchResult, RuleCheck]:
    """Match extracted vendor details against the approved vendor master."""
    raw_name = (extracted.vendor_name or "").strip()
    raw_tax = _clean_tax_id(extracted.vendor_tax_id)
    cleaned_target = _clean_name(raw_name)

    if not raw_name and not raw_tax:
        res = VendorMatchResult(
            matched=False,
            approval_status="UNREGISTERED",
            match_method="none",
            confidence=0.0,
            notes="No vendor name or tax ID found on the invoice.",
        )
        rule = RuleCheck(
            rule_id="RULE-VND-01",
            rule_name="Vendor is approved",
            category="vendor",
            status="FAIL",
            summary="Missing vendor identity; cannot verify against Approved Vendor Master.",
            details=res.model_dump(),
        )
        return res, rule

    best_vendor = None
    best_method = "none"
    best_conf = 0.0
    tax_verified = False

    # Pass 1: Tax ID match
    if raw_tax:
        for v in vendors:
            if _clean_tax_id(v.get("tax_id")) == raw_tax:
                best_vendor = v
                best_method = "tax_id_match"
                best_conf = 0.99
                tax_verified = True
                break

    # Pass 2: Exact canonical name or alias match
    if not best_vendor and raw_name:
        for v in vendors:
            if _clean_name(v["legal_name"]) == cleaned_target and cleaned_target:
                best_vendor = v
                best_method = "exact_name"
                best_conf = 0.98
                break
            for alias in v.get("aliases", []):
                if _clean_name(alias) == cleaned_target and cleaned_target:
                    best_vendor = v
                    best_method = "alias_match"
                    best_conf = 0.94
                    break
            if best_vendor:
                break

    # Pass 3: Fuzzy matching across legal name and aliases
    if not best_vendor and cleaned_target:
        top_score = 0.0
        for v in vendors:
            candidates = [v["legal_name"]] + list(v.get("aliases", []))
            for cand in candidates:
                score = SequenceMatcher(None, cleaned_target, _clean_name(cand)).ratio()
                if score > top_score:
                    top_score = score
                    if score >= 0.78:
                        best_vendor = v
                        best_method = "fuzzy_match"
                        best_conf = round(score, 3)

    if best_vendor and raw_tax and _clean_tax_id(best_vendor.get("tax_id")) == raw_tax:
        tax_verified = True

    if not best_vendor:
        res = VendorMatchResult(
            matched=False,
            approval_status="UNREGISTERED",
            match_method="none",
            confidence=0.0,
            notes=f"Vendor '{raw_name}' is not registered in the Approved Vendor Master.",
        )
        rule = RuleCheck(
            rule_id="RULE-VND-01",
            rule_name="Vendor is approved",
            category="vendor",
            status="FAIL",
            summary=f"Unregistered vendor '{raw_name}' requires Procurement onboarding before payment.",
            details=res.model_dump(),
        )
        return res, rule

    status_val = best_vendor["approval_status"]
    res = VendorMatchResult(
        matched=True,
        vendor_id=best_vendor["vendor_id"],
        canonical_name=best_vendor["legal_name"],
        approval_status=status_val,
        match_method=best_method,  # type: ignore[arg-type]
        confidence=best_conf,
        tax_id_verified=tax_verified,
        payment_terms=best_vendor.get("payment_terms"),
        notes=(
            f"Matched '{raw_name}' -> {best_vendor['legal_name']} ({best_vendor['vendor_id']}) "
            f"via {best_method.replace('_', ' ')}."
        ),
    )

    if status_val == "APPROVED":
        rule_status = "PASS" if best_method != "fuzzy_match" else "WARN"
        summary = f"{best_vendor['legal_name']} is an approved vendor."
    else:
        rule_status = "FAIL" if require_approved_vendor else "WARN"
        summary = (
            f"Vendor {best_vendor['legal_name']} ({best_vendor['vendor_id']}) has status {status_val}; "
            f"{'payments are blocked until onboarding/compliance completes.' if require_approved_vendor else 'allowed with warning per policy override.'}"
        )

    return res, RuleCheck(
        rule_id="RULE-VND-01",
        rule_name="Vendor is approved",
        category="vendor",
        status=rule_status,
        summary=summary,
        details=res.model_dump(),
    )


def check_bank_details(
    extracted: ExtractedInvoice,
    vendor_match: VendorMatchResult,
    vendor_record: Optional[dict[str, Any]],
) -> RuleCheck:
    """Payment-diversion fraud control: remit-to account on the invoice must equal the vendor master."""
    inv_acct = re.sub(r"\D", "", extracted.remit_bank_account or "")
    master_acct = re.sub(r"\D", "", (vendor_record or {}).get("bank_account") or "")

    def mask(d: str) -> str:
        return f"account ending {d[-4:]}" if d else "no account"

    if not inv_acct:
        vendor_match.bank_check = "not_on_invoice"
        return RuleCheck(
            rule_id="RULE-VND-02", rule_name="Bank account matches our records", category="vendor",
            status="PASS", summary="No bank account printed on invoice; payment will use the vendor-master account on file.",
            details={"invoice_account": None, "master_account": mask(master_acct)},
        )
    if not master_acct or not vendor_match.matched:
        vendor_match.bank_check = "no_master_record"
        return RuleCheck(
            rule_id="RULE-VND-02", rule_name="Bank account matches our records", category="vendor",
            status="WARN", summary=f"Invoice lists {mask(inv_acct)} but there is no verified master account to compare.",
            details={"invoice_account": mask(inv_acct), "master_account": None},
        )
    if inv_acct == master_acct:
        vendor_match.bank_check = "match"
        return RuleCheck(
            rule_id="RULE-VND-02", rule_name="Bank account matches our records", category="vendor",
            status="PASS", summary=f"Remit-to {mask(inv_acct)} matches the vendor master.",
            details={"invoice_account": mask(inv_acct), "master_account": mask(master_acct)},
        )
    vendor_match.bank_check = "mismatch"
    return RuleCheck(
        rule_id="RULE-VND-02", rule_name="Bank account matches our records", category="vendor",
        status="FAIL",
        summary=(
            f"Bank details CHANGED: invoice asks for payment to {mask(inv_acct)} "
            f"({extracted.remit_bank_name or 'unknown bank'}) but vendor master has {mask(master_acct)}. "
            "Possible payment-diversion fraud — verify by phone with a known vendor contact before paying."
        ),
        details={
            "invoice_account": mask(inv_acct),
            "invoice_bank": extracted.remit_bank_name,
            "master_account": mask(master_acct),
            "master_bank": (vendor_record or {}).get("bank_name"),
        },
    )


def verify_completeness_and_math(
    extracted: ExtractedInvoice,
    rules_cfg: BusinessRulesConfig,
) -> tuple[MathVerification, list[RuleCheck]]:
    """Verify mandatory AP audit fields and deterministic invoice arithmetic."""
    checks: list[RuleCheck] = []

    # 1. Critical Audit Fields Check
    missing: list[str] = []
    if not (extracted.invoice_number and extracted.invoice_number.strip()):
        missing.append("invoice_number")
    if not (extracted.invoice_date and extracted.invoice_date.strip()):
        missing.append("invoice_date")
    if not (extracted.vendor_name and extracted.vendor_name.strip()):
        missing.append("vendor_name")
    if extracted.total_amount is None or extracted.total_amount <= 0:
        missing.append("total_amount")

    if missing:
        checks.append(
            RuleCheck(
                rule_id="RULE-CMP-01",
                rule_name="Required fields present",
                category="completeness",
                status="FAIL",
                summary=f"Missing required invoice field(s): {', '.join(missing)}.",
                details={"missing_fields": missing},
            )
        )
    else:
        checks.append(
            RuleCheck(
                rule_id="RULE-CMP-01",
                rule_name="Required fields present",
                category="completeness",
                status="PASS",
                summary="Vendor, invoice number, invoice date and total are all present.",
                details={"missing_fields": []},
            )
        )

    # 2. Deterministic Math Check (never rely on LLM math)
    tol = max(rules_cfg.math_rounding_tolerance, 0.05)
    notes: list[str] = []
    line_errors: list[str] = []

    item_totals: list[float] = []
    for idx, li in enumerate(extracted.line_items, start=1):
        if li.quantity is not None and li.unit_price is not None and li.line_total is not None:
            expected_li = round(li.quantity * li.unit_price, 2)
            if abs(expected_li - li.line_total) > tol:
                line_errors.append(
                    f"Line {idx} ({li.description}): {li.quantity} x ${li.unit_price:,.2f} = "
                    f"${expected_li:,.2f}, printed ${li.line_total:,.2f}."
                )
        if li.line_total is not None:
            item_totals.append(float(li.line_total))

    line_sum = round(sum(item_totals), 2) if item_totals else None
    stated_sub = round(float(extracted.subtotal), 2) if extracted.subtotal is not None else None
    stated_tax = round(float(extracted.tax_amount), 2) if extracted.tax_amount is not None else None
    shipping = round(float(extracted.shipping_or_fees), 2) if extracted.shipping_or_fees is not None else 0.0
    stated_total = round(float(extracted.total_amount), 2) if extracted.total_amount is not None else None

    computed_pre_tax: Optional[float] = None
    computed_tax: Optional[float] = stated_tax
    computed_total: Optional[float] = None
    discrepancy: Optional[float] = None
    math_passed = True
    math_status = "PASS"

    if line_errors:
        math_passed = False
        math_status = "FAIL"
        notes.extend(line_errors)

    if extracted.tax_treatment == "embedded" and stated_total is not None:
        # Handle embedded tax gracefully (back-calculate implied tax if rate is known)
        if extracted.tax_rate_percent and extracted.tax_rate_percent > 0:
            rate = float(extracted.tax_rate_percent) / 100.0
            computed_pre_tax = round(stated_total / (1.0 + rate), 2)
            computed_tax = round(stated_total - computed_pre_tax, 2)
            notes.append(
                f"Tax embedded at {extracted.tax_rate_percent:.2f}%: back-calculated pre-tax "
                f"${computed_pre_tax:,.2f} + implied tax ${computed_tax:,.2f} = ${stated_total:,.2f}."
            )
        else:
            computed_pre_tax = stated_sub or line_sum
            notes.append("Tax marked embedded in line totals without separated rate.")

        if line_sum is not None:
            # Embedded invoices may list tax-inclusive lines summing to total_amount OR pre-tax lines
            diff_inclusive = abs((line_sum + shipping) - stated_total)
            diff_pretax = abs((line_sum + (computed_tax or 0.0) + shipping) - stated_total)
            min_diff = min(diff_inclusive, diff_pretax)
            if min_diff > max(tol, 0.25):
                math_passed = False
                math_status = "FAIL"
                discrepancy = round(stated_total - (line_sum + shipping), 2)
                notes.append(
                    f"Line items sum (${line_sum:,.2f}) does not reconcile with stated total (${stated_total:,.2f})."
                )
            else:
                computed_total = stated_total
                math_status = "WARN" if math_status == "PASS" else math_status
    else:
        # Separated, exempt, or unclear tax
        base_sub = line_sum if line_sum is not None else stated_sub
        if line_sum is not None and stated_sub is not None:
            sub_diff = round(stated_sub - line_sum, 2)
            if abs(sub_diff) > tol:
                math_passed = False
                math_status = "FAIL"
                notes.append(
                    f"Subtotal mismatch: line items sum to ${line_sum:,.2f}, printed subtotal is ${stated_sub:,.2f}."
                )

        if base_sub is not None and stated_total is not None:
            computed_pre_tax = base_sub
            tax_val = stated_tax or 0.0
            computed_total = round(base_sub + tax_val + shipping, 2)
            discrepancy = round(stated_total - computed_total, 2)
            if abs(discrepancy) > tol:
                math_passed = False
                math_status = "FAIL"
                notes.append(
                    f"Arithmetic discrepancy of ${discrepancy:+,.2f}: line items (${base_sub:,.2f}) + "
                    f"tax (${tax_val:,.2f}) + fees (${shipping:,.2f}) = ${computed_total:,.2f}, "
                    f"but invoice states Total Due ${stated_total:,.2f}."
                )
            else:
                notes.append(
                    f"Verified line items (${base_sub:,.2f}) + tax (${tax_val:,.2f}) + "
                    f"fees (${shipping:,.2f}) = ${computed_total:,.2f} matches printed total."
                )

    math_ver = MathVerification(
        passed=math_passed,
        status=math_status,  # type: ignore[arg-type]
        line_items_sum=line_sum,
        computed_pre_tax=computed_pre_tax,
        computed_tax=computed_tax,
        computed_total=computed_total,
        stated_subtotal=stated_sub,
        stated_tax=stated_tax,
        stated_total=stated_total,
        discrepancy_amount=discrepancy,
        notes=notes,
    )

    if math_status == "PASS":
        math_summary = notes[0] if notes else "Invoice arithmetic verified."
    elif math_status == "WARN":
        math_summary = notes[0] if notes else "Embedded tax reconciled cleanly via back-calculation."
    else:
        math_summary = " ".join(notes) if notes else "Invoice arithmetic check failed."

    checks.append(
        RuleCheck(
            rule_id="RULE-MTH-01",
            rule_name="Line items and totals add up",
            category="math",
            status=math_status,  # type: ignore[arg-type]
            summary=math_summary,
            details=math_ver.model_dump(),
        )
    )
    return math_ver, checks


def _dup_rule(res: DuplicateCheckResult, status: str) -> RuleCheck:
    return RuleCheck(
        rule_id="RULE-DUP-01",
        rule_name="Not a duplicate",
        category="duplicate",
        status=status,  # type: ignore[arg-type]
        summary=res.reason,
        details=res.model_dump(),
    )


def _days_apart(a: Optional[str], b: Optional[str]) -> Optional[int]:
    try:
        d1 = datetime.strptime(str(a)[:10], "%Y-%m-%d")
        d2 = datetime.strptime(str(b)[:10], "%Y-%m-%d")
        return abs((d1 - d2).days)
    except (TypeError, ValueError):
        return None


def check_duplicates(
    extracted: ExtractedInvoice,
    vendor_match: VendorMatchResult,
    po_number: Optional[str],
    existing_runs: list[dict[str, Any]],
    rules_cfg: BusinessRulesConfig,
    file_sha256: Optional[str] = None,
) -> tuple[DuplicateCheckResult, RuleCheck]:
    """Five-tier duplicate detection against the FULL history (paid + open + held), not just open items:
    0 identical file · 1 exact invoice # · 2 normalised invoice # · 3 content fingerprint · 4 fuzzy near-duplicate."""
    inv_no = (extracted.invoice_number or "").strip()
    inv_norm = normalize_invoice_id(inv_no)
    total = round(float(extracted.total_amount), 2) if extracted.total_amount is not None else None

    # Tier 0: byte-identical file already processed (same PDF forwarded twice)
    if file_sha256:
        for prior in existing_runs:
            if prior.get("file_sha256") == file_sha256:
                res = DuplicateCheckResult(
                    is_duplicate=True,
                    match_tier="file_hash",
                    matched_run_id=prior["run_id"],
                    matched_invoice_number=prior.get("invoice_number"),
                    matched_date=prior.get("invoice_date"),
                    matched_amount=prior.get("total_amount"),
                    similarity=1.0,
                    reason=(
                        f"Identical PDF (SHA-256 match) was already processed in run {prior['run_id']} "
                        f"({prior.get('decision_label', prior.get('decision'))})."
                    ),
                )
                return res, _dup_rule(res, "FAIL")

    suspect: Optional[DuplicateCheckResult] = None
    for prior in existing_runs:
        same_vendor = False
        if vendor_match.vendor_id and prior.get("vendor_id"):
            same_vendor = vendor_match.vendor_id == prior["vendor_id"]
        elif extracted.vendor_name and prior.get("vendor_name_extracted"):
            same_vendor = _clean_name(extracted.vendor_name) == _clean_name(prior["vendor_name_extracted"])

        if not same_vendor:
            continue

        prior_inv = (prior.get("invoice_number") or "").strip()
        prior_norm = prior.get("invoice_number_norm") or normalize_invoice_id(prior_inv)

        # Tier 1: Exact invoice ID
        if inv_no and prior_inv and inv_no.upper() == prior_inv.upper():
            res = DuplicateCheckResult(
                is_duplicate=True,
                match_tier="exact_invoice_id",
                matched_run_id=prior["run_id"],
                matched_invoice_number=prior_inv,
                matched_date=prior.get("invoice_date"),
                matched_amount=prior.get("total_amount"),
                reason=(
                    f"Exact duplicate of previously processed invoice {prior_inv} "
                    f"(Run {prior['run_id']}, status: {prior['decision_label']})."
                ),
            )
            return res, _dup_rule(res, "FAIL")

        # Tier 2: Normalized invoice ID (catches -REV, -R, -COPY, punctuation differences)
        if inv_norm and prior_norm and inv_norm == prior_norm:
            res = DuplicateCheckResult(
                is_duplicate=True,
                match_tier="normalized_invoice_id",
                matched_run_id=prior["run_id"],
                matched_invoice_number=prior_inv,
                matched_date=prior.get("invoice_date"),
                matched_amount=prior.get("total_amount"),
                reason=(
                    f"Normalized invoice ID '{inv_no}' ({inv_norm}) matches prior invoice "
                    f"'{prior_inv}' (Run {prior['run_id']}, amount ${float(prior.get('total_amount') or 0):,.2f})."
                ),
            )
            return res, _dup_rule(res, "FAIL")

        # Tier 3: Content fingerprint (same vendor + same PO + same amount within date window)
        prior_total = round(float(prior.get("total_amount") or 0), 2)
        if (
            po_number
            and prior.get("po_number")
            and po_number.upper() == str(prior["po_number"]).upper()
            and total is not None
            and abs(total - prior_total) <= 0.01
        ):
            within_window = True
            if extracted.invoice_date and prior.get("invoice_date"):
                try:
                    d1 = datetime.strptime(extracted.invoice_date[:10], "%Y-%m-%d")
                    d2 = datetime.strptime(str(prior["invoice_date"])[:10], "%Y-%m-%d")
                    within_window = abs((d1 - d2).days) <= rules_cfg.duplicate_window_days
                except ValueError:
                    within_window = True
            if within_window:
                res = DuplicateCheckResult(
                    is_duplicate=True,
                    match_tier="content_fingerprint",
                    matched_run_id=prior["run_id"],
                    matched_invoice_number=prior_inv,
                    matched_date=prior.get("invoice_date"),
                    matched_amount=prior_total,
                    reason=(
                        f"Content fingerprint collision: same vendor, PO ({po_number}), and exact amount "
                        f"(${total:,.2f}) as prior invoice {prior_inv} (Run {prior['run_id']})."
                    ),
                )
                return res, _dup_rule(res, "FAIL")

        # Tier 4: fuzzy near-duplicate — similar invoice # + same amount within the window.
        # Not certain enough to auto-reject (vendors do reuse number formats), so HOLD for a human.
        if suspect is None and inv_norm and prior_norm and total is not None and abs(total - prior_total) <= 0.01:
            sim = SequenceMatcher(None, inv_norm, prior_norm).ratio()
            days = _days_apart(extracted.invoice_date, prior.get("invoice_date"))
            if sim >= 0.8 and (days is None or days <= rules_cfg.duplicate_window_days):
                suspect = DuplicateCheckResult(
                    is_duplicate=False,
                    is_suspected=True,
                    match_tier="fuzzy_near_duplicate",
                    matched_run_id=prior["run_id"],
                    matched_invoice_number=prior_inv,
                    matched_date=prior.get("invoice_date"),
                    matched_amount=prior_total,
                    similarity=round(sim, 3),
                    reason=(
                        f"Possible duplicate: invoice # '{inv_no}' is {sim:.0%} similar to prior '{prior_inv}' "
                        f"with the identical amount ${total:,.2f}"
                        + (f", {days} days apart" if days is not None else "")
                        + f" (Run {prior['run_id']}). Needs human confirmation."
                    ),
                )

    if suspect is not None:
        return suspect, _dup_rule(suspect, "FAIL")

    clean = DuplicateCheckResult(
        is_duplicate=False,
        reason="Not a duplicate — no earlier invoice has the same file, number, or vendor + PO + amount.",
    )
    return clean, _dup_rule(clean, "PASS")


def evaluate_po_and_tolerance(
    extracted: ExtractedInvoice,
    vendor_match: VendorMatchResult,
    po_match: POMatchResult,
    rules_cfg: BusinessRulesConfig,
) -> tuple[list[RuleCheck], dict[str, Any]]:
    """PO ownership/currency, balance & tolerance — then the authority cap, which applies on EVERY path
    (bug fix: exact-match and split-PO paths used to return before the cap was checked)."""
    checks, fin_summary = _evaluate_po(extracted, vendor_match, po_match, rules_cfg)
    inv_total = round(float(extracted.total_amount or 0), 2)
    if inv_total > rules_cfg.auto_approve_max_amount:
        checks.append(
            RuleCheck(
                rule_id="RULE-AUTH-01",
                rule_name="Within auto-approval limit",
                category="tolerance",
                status="FAIL",
                summary=(
                    f"Invoice ${inv_total:,.2f} is above the ${rules_cfg.auto_approve_max_amount:,.2f} "
                    "auto-approval limit; a controller must sign off."
                ),
                details={"amount": inv_total, "limit": rules_cfg.auto_approve_max_amount},
            )
        )
    return checks, fin_summary


def _evaluate_po(
    extracted: ExtractedInvoice,
    vendor_match: VendorMatchResult,
    po_match: POMatchResult,
    rules_cfg: BusinessRulesConfig,
) -> tuple[list[RuleCheck], dict[str, Any]]:
    """Evaluate PO ownership, currency, split billing balance, and variance tolerances."""
    checks: list[RuleCheck] = []
    inv_total = round(float(extracted.total_amount), 2) if extracted.total_amount is not None else 0.0

    fin_summary: dict[str, Any] = {
        "po_total": None,
        "previously_invoiced": None,
        "remaining_before": None,
        "this_invoice_total": inv_total,
        "remaining_after": None,
        "variance_amount": None,
        "variance_percent": None,
        "within_tolerance": None,
        "savings_protected": 0.0,
    }

    if not po_match.matched or not po_match.po_data:
        checks.append(
            RuleCheck(
                rule_id="RULE-PO-01",
                rule_name="Purchase order found",
                category="po_match",
                status="FAIL",
                summary=po_match.rationale or "Could not match invoice to any open Purchase Order (explicit or implied).",
                details={"method": po_match.match_method, "candidates": [c.model_dump() for c in po_match.candidates]},
            )
        )
        return checks, fin_summary

    po = po_match.po_data
    po_total = round(float(po["total_amount"]), 2)
    prev_invoiced = round(float(po["invoiced_to_date"]), 2)
    remaining_before = round(po_total - prev_invoiced, 2)
    remaining_after = round(remaining_before - inv_total, 2)

    fin_summary.update(
        {
            "po_total": po_total,
            "previously_invoiced": prev_invoiced,
            "cumulative_billed_incl_this": round(prev_invoiced + inv_total, 2),
            "remaining_before": remaining_before,
            "remaining_after": remaining_after,
        }
    )

    # 1. PO Match Rule
    match_status = "PASS" if po_match.match_method == "explicit_po_lookup" else "WARN"
    match_note = (
        f"{po['po_number']} is printed on the invoice ({po['description']})."
        if po_match.match_method == "explicit_po_lookup"
        else f"No PO printed — inferred {po['po_number']} by deterministic scoring ({po_match.confidence:.2f}): {po_match.rationale}"
    )
    checks.append(
        RuleCheck(
            rule_id="RULE-PO-01",
            rule_name="Purchase order found",
            category="po_match",
            status=match_status,  # type: ignore[arg-type]
            summary=match_note,
            details={"method": po_match.match_method, "po_number": po["po_number"], "rationale": po_match.rationale},
        )
    )

    # 2. Vendor-PO Ownership & Currency Check
    if vendor_match.vendor_id and po["vendor_id"] != vendor_match.vendor_id:
        checks.append(
            RuleCheck(
                rule_id="RULE-PO-02",
                rule_name="PO belongs to this vendor & currency",
                category="po_match",
                status="FAIL",
                summary=(
                    f"Vendor mismatch: invoice vendor {vendor_match.vendor_id} does not own "
                    f"{po['po_number']} (issued to {po['vendor_id']})."
                ),
                details={"invoice_vendor": vendor_match.vendor_id, "po_vendor": po["vendor_id"]},
            )
        )
        return checks, fin_summary

    if extracted.currency.upper() != str(po["currency"]).upper():
        checks.append(
            RuleCheck(
                rule_id="RULE-PO-02",
                rule_name="PO belongs to this vendor & currency",
                category="po_match",
                status="FAIL",
                summary=f"Currency mismatch: invoice is {extracted.currency}, PO is {po['currency']}.",
                details={"invoice_currency": extracted.currency, "po_currency": po["currency"]},
            )
        )
        return checks, fin_summary

    checks.append(
        RuleCheck(
            rule_id="RULE-PO-02",
            rule_name="PO belongs to this vendor & currency",
            category="po_match",
            status="PASS",
            summary=f"The PO was issued to {po['vendor_name']}, in {po['currency']} — matches the invoice.",
            details={"po_vendor": po["vendor_id"], "currency": po["currency"]},
        )
    )

    # 3. Balance, Split-Billing & Tolerance Check
    if remaining_before <= 0.01:
        overage = inv_total
        fin_summary["variance_amount"] = overage
        fin_summary["variance_percent"] = round((overage / po_total) * 100, 2) if po_total else 100.0
        fin_summary["within_tolerance"] = False
        fin_summary["savings_protected"] = overage
        checks.append(
            RuleCheck(
                rule_id="RULE-TOL-01",
                rule_name="Amount fits the PO balance",
                category="tolerance",
                status="FAIL",
                summary=(
                    f"{po['po_number']} is already closed/fully invoiced (${prev_invoiced:,.2f} of ${po_total:,.2f}); "
                    f"remaining balance is $0.00."
                ),
                details=fin_summary,
            )
        )
        return checks, fin_summary

    # Variance relative to remaining PO balance
    variance_amt = round(inv_total - remaining_before, 2)
    variance_pct = round((abs(variance_amt) / po_total) * 100, 2) if po_total else 0.0
    fin_summary["variance_amount"] = variance_amt
    fin_summary["variance_percent"] = round((variance_amt / po_total) * 100, 2) if po_total else 0.0

    # Case A: Partial draw on a split-billing PO (under remaining balance)
    if po.get("allow_split_billing") and variance_amt < -0.05:
        fin_summary["within_tolerance"] = True
        checks.append(
            RuleCheck(
                rule_id="RULE-TOL-01",
                rule_name="Amount fits the PO balance",
                category="tolerance",
                status="PASS",
                summary=(
                    f"Valid split-PO partial invoice of ${inv_total:,.2f} against ${remaining_before:,.2f} remaining "
                    f"(${remaining_after:,.2f} left on {po['po_number']})."
                ),
                details=fin_summary,
            )
        )
        return checks, fin_summary

    # Case B: Exact match to remaining balance
    if abs(variance_amt) <= max(rules_cfg.math_rounding_tolerance, 0.05):
        fin_summary["within_tolerance"] = True
        checks.append(
            RuleCheck(
                rule_id="RULE-TOL-01",
                rule_name="Amount fits the PO balance",
                category="tolerance",
                status="PASS",
                summary=f"Invoice total (${inv_total:,.2f}) matches PO balance (${remaining_before:,.2f}) exactly.",
                details=fin_summary,
            )
        )
        return checks, fin_summary

    # Case C: Under-billing on a single-shipment PO → partial invoice, low risk, but worth a note
    if variance_amt < -0.05:
        fin_summary["within_tolerance"] = True
        fin_summary["partial_invoice"] = True
        checks.append(
            RuleCheck(
                rule_id="RULE-TOL-01",
                rule_name="Amount fits the PO balance",
                category="tolerance",
                status="WARN",
                summary=(
                    f"Partial invoice: ${inv_total:,.2f} is ${-variance_amt:,.2f} below the ${remaining_before:,.2f} "
                    f"remaining on {po['po_number']}, which is a single-shipment PO. Confirm the rest isn't billed separately."
                ),
                details=fin_summary,
            )
        )
        return checks, fin_summary

    # Case D: Over-billing → tolerance applies (BOTH % and $ limits must hold)
    within_pct = variance_pct <= rules_cfg.price_tolerance_percent
    within_amt = abs(variance_amt) <= rules_cfg.price_tolerance_amount
    within_tol = within_pct and within_amt
    fin_summary["within_tolerance"] = within_tol

    if within_tol:
        checks.append(
            RuleCheck(
                rule_id="RULE-TOL-01",
                rule_name="Amount fits the PO balance",
                category="tolerance",
                status="WARN",
                summary=(
                    f"Billed ${variance_amt:,.2f} ({fin_summary['variance_percent']:+.2f}%) over the PO balance — inside "
                    f"the allowed tolerance (≤ {rules_cfg.price_tolerance_percent:.1f}% and ≤ ${rules_cfg.price_tolerance_amount:,.2f})."
                ),
                details=fin_summary,
            )
        )
    else:
        fin_summary["savings_protected"] = variance_amt
        checks.append(
            RuleCheck(
                rule_id="RULE-TOL-01",
                rule_name="Amount fits the PO balance",
                category="tolerance",
                status="FAIL",
                summary=(
                    f"Over-billed: invoice ${inv_total:,.2f} vs ${remaining_before:,.2f} left on the PO — "
                    f"${variance_amt:,.2f} ({fin_summary['variance_percent']:+.2f}%) over, beyond the allowed "
                    f"{rules_cfg.price_tolerance_percent:.1f}% / ${rules_cfg.price_tolerance_amount:,.2f}."
                ),
                details=fin_summary,
            )
        )

    return checks, fin_summary


# Reason codes → human label. Ordered rules in decide(); first matching tier wins.
REASON_LABELS = {
    "DUPLICATE_CONFIRMED": "Duplicate of an invoice already in the ledger",
    "DUPLICATE_SUSPECTED": "Looks like a near-duplicate — needs confirmation",
    "MISSING_MANDATORY_FIELDS": "Mandatory invoice fields missing",
    "MATH_ERROR": "Invoice arithmetic does not reconcile",
    "EXTRACTION_FAILED": "AI extraction could not produce a valid record",
    "PROMPT_INJECTION": "Invoice contains instructions aimed at the AI",
    "HIDDEN_TEXT": "Invoice contains text invisible to a human reader",
    "UNGROUNDED_CRITICAL_FIELD": "An extracted key value is not printed on the document",
    "BANK_DETAILS_CHANGED": "Remit-to bank account differs from vendor master",
    "VENDOR_NOT_APPROVED": "Vendor is not approved for payment",
    "PO_NOT_FOUND": "No purchase order could be matched",
    "PO_AMBIGUOUS": "Several purchase orders could match",
    "PO_VENDOR_OR_CURRENCY_MISMATCH": "PO belongs to another vendor or currency",
    "OVER_TOLERANCE": "Amount exceeds PO balance beyond tolerance",
    "OVER_AUTHORITY_LIMIT": "Amount exceeds auto-approval authority",
    "WITHIN_TOLERANCE_VARIANCE": "Small variance within tolerance",
    "IMPLIED_PO": "PO inferred (not printed on invoice)",
    "SCANNED_DOCUMENT": "Scanned document read with OCR",
    "FUZZY_VENDOR_MATCH": "Vendor matched by fuzzy name",
    "EMBEDDED_TAX": "Tax embedded in totals (back-calculated)",
    "MINOR_FIELD_UNVERIFIED": "A non-critical value could not be traced to the document",
    "PARTIAL_INVOICE": "Partial invoice on a single-shipment PO",
    "HIDDEN_TEXT_PRESENT": "Document contains text invisible to a human reader",
    "NOT_AN_INVOICE": "Document is not an invoice",
    "DOCUMENT_TYPE_UNCERTAIN": "Unclear whether this document is an invoice",
    "CREDIT_NOTE": "Document is a credit note, not a bill",
    "UNREADABLE_DOCUMENT": "File is not a readable PDF invoice",
    "SYSTEM_ERROR": "Processing error — routed to a human",
}


def _status(all_checks: list[RuleCheck], rule_id: str) -> Optional[str]:
    statuses = [c.status for c in all_checks if c.rule_id == rule_id]
    if "FAIL" in statuses:
        return "FAIL"
    if "WARN" in statuses:
        return "WARN"
    return statuses[0] if statuses else None


def decide(
    doc: DocumentIngestResult,
    vendor_match: VendorMatchResult,
    math_ver: MathVerification,
    dup_res: DuplicateCheckResult,
    po_match: POMatchResult,
    all_checks: list[RuleCheck],
    fin_summary: dict[str, Any],
    inv_total: float,
) -> tuple[str, str, str, float, list[str]]:
    """Deterministic decision. Returns (code, label, severity, amount_protected, reason_codes).

    Priority:  REJECT_DUPLICATE  >  REJECT_INCOMPLETE  >  HOLD_FOR_REVIEW  >  APPROVE_WITH_NOTE  >  AUTO_APPROVE
    (exception: an incomplete invoice that also carries a fraud signal is HELD for a person, not returned)
    """
    s = lambda rid: _status(all_checks, rid)  # noqa: E731

    # Tier 1 — confirmed duplicate: never pay twice
    if dup_res.is_duplicate:
        return "REJECT_DUPLICATE", "Rejected — Duplicate Invoice", "danger", inv_total, ["DUPLICATE_CONFIRMED"]

    # Tier 2 — the document itself is not payable as issued → return to vendor
    reject: list[str] = []
    if s("RULE-CMP-01") == "FAIL":
        reject.append("MISSING_MANDATORY_FIELDS")
    if not math_ver.passed:
        reject.append("MATH_ERROR")
    # …unless it also carries a fraud signal. "Return to vendor" would send it (and the email) straight back to a
    # possible fraudster with nobody internal ever seeing it, so fraud signals always go to a person first.
    fraud: list[str] = []
    if s("RULE-GRD-01") == "FAIL":
        fraud.append("PROMPT_INJECTION")
    if s("RULE-GRD-02") == "FAIL":
        fraud.append("HIDDEN_TEXT")
    if s("RULE-VND-02") == "FAIL":
        fraud.append("BANK_DETAILS_CHANGED")
    if reject and fraud:
        return "HOLD_FOR_REVIEW", "Held — Exception Review", "warning", round(float(inv_total or 0), 2), fraud + reject
    if reject:
        saved = abs(math_ver.discrepancy_amount) if math_ver.discrepancy_amount else inv_total
        return "REJECT_INCOMPLETE", "Rejected — Return to Vendor", "danger", round(float(saved or 0), 2), reject

    # Tier 3 — anything a human must look at
    hold: list[str] = []
    if s("RULE-GRD-01") == "FAIL":
        hold.append("PROMPT_INJECTION")
    if s("RULE-GRD-02") == "FAIL":
        hold.append("HIDDEN_TEXT")
    if s("RULE-GRD-03") == "FAIL":
        hold.append("UNGROUNDED_CRITICAL_FIELD")
    if s("RULE-EXT-01") == "FAIL":
        hold.append("EXTRACTION_FAILED")
    if s("RULE-VND-02") == "FAIL":
        hold.append("BANK_DETAILS_CHANGED")
    if s("RULE-VND-01") == "FAIL":
        hold.append("VENDOR_NOT_APPROVED")
    if dup_res.is_suspected:
        hold.append("DUPLICATE_SUSPECTED")
    if not po_match.matched:
        hold.append("PO_AMBIGUOUS" if po_match.match_method == "ambiguous" else "PO_NOT_FOUND")
    if s("RULE-PO-02") == "FAIL":
        hold.append("PO_VENDOR_OR_CURRENCY_MISMATCH")
    if s("RULE-TOL-01") == "FAIL":
        hold.append("OVER_TOLERANCE")
    if s("RULE-AUTH-01") == "FAIL":
        hold.append("OVER_AUTHORITY_LIMIT")
    if hold:
        if s("RULE-GRD-02") == "WARN":
            hold.append("HIDDEN_TEXT_PRESENT")
        saved = float(fin_summary.get("savings_protected") or 0.0) or inv_total
        return "HOLD_FOR_REVIEW", "Held — Exception Review", "warning", round(saved, 2), hold

    # Tier 4 — payable, but leave an audit note
    notes: list[str] = []
    if s("RULE-TOL-01") == "WARN":
        notes.append("PARTIAL_INVOICE" if fin_summary.get("partial_invoice") else "WITHIN_TOLERANCE_VARIANCE")
    if po_match.match_method == "implied_scored_match":
        notes.append("IMPLIED_PO")
    if doc.extraction_method != "digital_text":
        notes.append("SCANNED_DOCUMENT")
    if vendor_match.match_method == "fuzzy_match":
        notes.append("FUZZY_VENDOR_MATCH")
    if math_ver.status == "WARN":
        notes.append("EMBEDDED_TAX")
    if s("RULE-GRD-03") == "WARN":
        notes.append("MINOR_FIELD_UNVERIFIED")
    if s("RULE-GRD-02") == "WARN":
        notes.append("HIDDEN_TEXT_PRESENT")
    if notes:
        return "APPROVE_WITH_NOTE", "Approved with Audit Note", "success", 0.0, notes

    return "AUTO_APPROVE", "Auto-Approved for Payment", "success", 0.0, []
