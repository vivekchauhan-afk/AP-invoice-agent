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


