"""End-to-end streaming invoice pipeline: PDF in → reasoned decision out, every stage visible.

    1 intake      File validation guardrail (signature, size, pages, encryption, SHA-256)
    2 ingest      Text layer or OCR (deskew + RapidOCR), tables, hidden-text scan, page previews
    3 guard       Prompt-injection guardrail (regex + hidden text + gpt-oss-safeguard classifier)
    4 extract     GPT-OSS-120B structured extraction (strict schema, 429 → 20B fallback)
    5 grounding   Pydantic contract + every key value traced back to the PDF text
    6 vendor      Vendor master match + remit-to bank account fraud check
    7 math        Mandatory fields + deterministic arithmetic (never LLM math)
    8 po_match    Explicit lookup or deterministic implied-PO scoring + balance/tolerance
    9 duplicate   5-tier duplicate detection against the full ledger
   10 decision    Ordered rules → decision + reason codes; LLM writes the explanation (numbers verified)
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import time
import uuid
from pathlib import Path
from typing import Any, Generator, Optional

from app.config import BusinessRulesConfig
from app.database import LedgerDB, utc_now_iso
from app.groq_client import GroqInvoiceLLM, LLMOutputError
from app.guardrails import (
    ground_invoice,
    invoice_signals,
    mask_account,
    scan_for_injection,
    unverified_numbers,
    validate_pdf_file,
)
from app.models import (
    DocumentIngestResult,
    DuplicateCheckResult,
    ExtractedInvoice,
    FinalDecision,
    GuardrailReport,
    InjectionFinding,
    LLMCallTrace,
    MathVerification,
    POMatchResult,
    PipelineStageEvent,
    RuleCheck,
    VendorMatchResult,
)
from app.pdf_extractor import extract_pdf_document
from app.po_matcher import match_purchase_order
from app.rules_engine import (
    REASON_LABELS,
    check_bank_details,
    check_duplicates,
    decide,
    evaluate_po_and_tolerance,
    resolve_vendor,
    verify_completeness_and_math,
)
from app.seed_data import normalize_invoice_id

# Plain-English stage names — the audience is an AP manager, not an engineer.
STAGES = [
    ("intake", "Check the file"),
    ("ingest", "Read the document"),
    ("guard", "Scan for hidden instructions"),
    ("extract", "AI reads the invoice"),
    ("grounding", "Verify the AI's reading"),
    ("vendor", "Check vendor & bank details"),
    ("math", "Check fields & totals"),
    ("po_match", "Match the purchase order"),
    ("duplicate", "Check for duplicates"),
    ("decision", "Decide & explain"),
]
STAGE_INDEX = {k: i for i, (k, _) in enumerate(STAGES, 1)}

AP_LEAD_EMAIL = "ap-lead@company.example.com"

FIELD_LABELS = {
    "vendor_name": "vendor name", "invoice_number": "invoice number", "po_number_explicit": "PO number",
    "vendor_tax_id": "tax ID", "remit_bank_account": "bank account", "invoice_date": "invoice date",
    "total_amount": "total", "subtotal": "subtotal", "tax_amount": "tax", "shipping_or_fees": "fees",
}


def _field_label(field: str) -> str:
    if field.startswith("line_"):
        num, _, attr = field.partition(".")
        return f"line {num.split('_')[1]} {attr.replace('_', ' ')}"
    return FIELD_LABELS.get(field, field.replace("_", " "))


_UNICODE_DASHES = str.maketrans({"‐": "-", "‑": "-", "‒": "-", "–": "-", "−": "-", " ": " "})


def _clean_llm_text(value: Any) -> Any:
    """Models often write IDs with typographic hyphens (INV‑VPM‑302 uses U+2011). Normalise them to plain ASCII so an
    emailed invoice number still matches the ERP when someone searches for it."""
    if isinstance(value, str):
        return value.translate(_UNICODE_DASHES)
    if isinstance(value, list):
        return [_clean_llm_text(v) for v in value]
    if isinstance(value, dict):
        return {k: _clean_llm_text(v) for k, v in value.items()}
    return value


def explanation_prose(expl: dict[str, Any]) -> str:
    """Everything the explanation model wrote, as plain text for the number fact-check.
    ensure_ascii=False matters: with the default, json.dumps turns '‑302' into the literal text '\\u2011302', and the
    checker then 'finds' a made-up number 2011302 and wrongly discards a correct explanation."""
    return " ".join([expl.get("executive_summary") or "", *(expl.get("reasoning_bullets") or []),
                     expl.get("recommended_next_action") or "",
                     json.dumps(expl.get("communication_draft") or {}, ensure_ascii=False)])


def _sse(event_type: str, data: dict[str, Any]) -> str:
    return f"event: {event_type}\ndata: {json.dumps(data, default=str)}\n\n"


def _stage(key: str, status: str, summary: str, duration_ms: Optional[int] = None,
           payload: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    return PipelineStageEvent(
        stage_index=STAGE_INDEX[key],
        stage_key=key,
        stage_title=dict(STAGES)[key],
        status=status,  # type: ignore[arg-type]
        duration_ms=duration_ms,
        summary=summary,
        payload=payload,
    ).model_dump()


def _status_of(checks: list[RuleCheck]) -> str:
    if any(c.status == "FAIL" for c in checks):
        return "failed"
    if any(c.status == "WARN" for c in checks):
        return "warning"
    return "passed"


def _template_explanation(
    code: str, label: str, reasons: list[str], extracted: ExtractedInvoice, vendor: VendorMatchResult,
    checks: list[RuleCheck], vendor_email: str, buyer_email: Optional[str],
) -> dict[str, Any]:
    """Deterministic fallback explanation (used if the LLM is unavailable or its numbers don't verify)."""
    who = vendor.canonical_name or extracted.vendor_name or "Unknown vendor"
    inv = extracted.invoice_number or "(no invoice #)"
    amt = f"{extracted.currency} {extracted.total_amount:,.2f}" if extracted.total_amount is not None else "an unknown amount"
    fails = [c for c in checks if c.status == "FAIL"]
    warns = [c for c in checks if c.status == "WARN"]
    lead = (fails or warns or [None])[0]
    summary = f"{who} invoice {inv} for {amt} — {label}."
    if reasons:
        summary += " Reasons: " + "; ".join(REASON_LABELS.get(r, r).lower() for r in reasons) + "."
    elif lead is None:
        summary += " Every control passed: vendor, bank details, math, PO balance, duplicates and guardrails."
    bullets = [f"{c.rule_name}: {c.summary}" for c in (fails + warns)][:6] or [
        f"{c.rule_name}: {c.summary}" for c in checks if c.status == "PASS"
    ][:5]
    next_action = {
        "AUTO_APPROVE": "Voucher is queued for the next payment batch; no action needed.",
        "APPROVE_WITH_NOTE": "Voucher is queued for payment; the audit note is attached for month-end review.",
        "HOLD_FOR_REVIEW": "The AP admin must check the flagged items in the Review queue and approve or reject before payment.",
        "REJECT_DUPLICATE": "Do not pay. Notify the vendor that this invoice was already received/paid.",
        "REJECT_INCOMPLETE": "Do not pay. Return the invoice to the vendor for correction and re-issue.",
    }[code]
    draft = None
    if code not in ("AUTO_APPROVE", "APPROVE_WITH_NOTE"):
        # Fraud signals go internally — never to a contact printed on a possibly-forged invoice.
        internal = any(r in reasons for r in ("BANK_DETAILS_CHANGED", "PROMPT_INJECTION", "HIDDEN_TEXT", "SYSTEM_ERROR"))
        if internal:
            to = AP_LEAD_EMAIL
        elif code == "HOLD_FOR_REVIEW":
            to = buyer_email or AP_LEAD_EMAIL
        else:
            to = vendor_email
        body_lines = [f"- {REASON_LABELS.get(r, r)}" for r in reasons]
        draft = {
            "recipient": to,
            "subject": f"{label}: {who} invoice {inv}",
            "body": (
                f"Hello,\n\nInvoice {inv} from {who} ({amt}) was not approved for payment:\n"
                + "\n".join(body_lines)
                + ("\n\n" + lead.summary if lead is not None else "")
                + "\n\nPlease review and advise.\n\nThanks,\nAccounts Payable"
            ),
        }
    return {
        "executive_summary": summary,
        "reasoning_bullets": bullets,
        "recommended_next_action": next_action,
        "communication_draft": draft,
    }


def run_invoice_pipeline_stream(
    pdf_path: Path,
    db: LedgerDB,
    api_key_override: Optional[str] = None,
    model_override: Optional[str] = None,
    reasoning_override: Optional[str] = None,
    submitted_by: Optional[str] = None,
) -> Generator[str, None, None]:
    pipeline_start = time.perf_counter()
    run_id = f"RUN-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    rules: BusinessRulesConfig = db.get_rules_config()
    model = model_override or rules.groq_model
    effort = reasoning_override or rules.groq_reasoning_effort

    traces: list[LLMCallTrace] = []
    history: list[dict[str, Any]] = []
    checks: list[RuleCheck] = []
    done_keys: set[str] = set()
    state: dict[str, Optional[str]] = {"running": None, "error": None}

    def emit(ev: dict[str, Any]) -> str:
        if ev["status"] == "running":
            state["running"] = ev["stage_key"]
        else:
            history.append(ev)
            done_keys.add(ev["stage_key"])
            if state["running"] == ev["stage_key"]:
                state["running"] = None
        return _sse("stage", ev)

    yield _sse("run_started", {
        "run_id": run_id, "filename": pdf_path.name, "model": model, "reasoning_effort": effort,
        "stages": [{"index": i, "key": k, "title": t} for i, (k, t) in enumerate(STAGES, 1)],
    })

    # Mutable state shared with the early-finalise helper
    doc: Optional[DocumentIngestResult] = None
    guard = GuardrailReport()
    extracted = ExtractedInvoice()
    grounding: list = []
    vendor = VendorMatchResult(matched=False)
    math_ver = MathVerification(passed=True, status="PASS")
    po_match = POMatchResult(matched=False)
    dup = DuplicateCheckResult(is_duplicate=False)
    fin: dict[str, Any] = {}

    def finalize(code: str, label: str, severity: str, reasons: list[str], saved: float,
                 explanation: dict[str, Any], source: str, erp: Optional[dict[str, Any]] = None) -> Generator[str, None, None]:
        for k in STAGE_INDEX:
            if k in done_keys or k == "decision":
                continue
            if k == state["running"]:  # the stage that was interrupted by an error must not look "skipped"
                yield emit(_stage(k, "failed", f"Stopped by an error: {state['error'] or 'unknown error'}"))
            else:
                yield emit(_stage(k, "skipped", "Not needed — an earlier check already decided the outcome."))
        decision = FinalDecision(
            decision=code,  # type: ignore[arg-type]
            decision_label=label,
            severity=severity,  # type: ignore[arg-type]
            reason_codes=reasons,
            executive_summary=explanation["executive_summary"],
            reasoning_bullets=explanation["reasoning_bullets"],
            recommended_next_action=explanation["recommended_next_action"],
            explanation_source=source,  # type: ignore[arg-type]
            financial_summary=fin,
            erp_voucher_payload=erp,
            communication_draft=explanation.get("communication_draft"),
        )
        total_ms = int((time.perf_counter() - pipeline_start) * 1000)
        dec_status = {"success": "passed", "warning": "warning", "danger": "failed"}[severity]
        plain = "; ".join(REASON_LABELS.get(r, r).lower() for r in reasons[:3]) + ("…" if len(reasons) > 3 else "")
        yield emit(_stage("decision", dec_status, label + (f" — {plain}" if reasons else ""),
                          None, decision.model_dump()))

        ext_out = extracted.model_dump()
        ext_out["remit_bank_account"] = mask_account(ext_out.get("remit_bank_account"))
        grd_out = []
        for g in grounding:
            gd = g.model_dump()
            if gd["field"] == "remit_bank_account":
                gd["value"] = mask_account(gd["value"])
                gd["evidence"] = "(masked)" if gd.get("evidence") else None
            grd_out.append(gd)

        result = {
            "run_id": run_id,
            "created_at": utc_now_iso(),
            "processing_ms": total_ms,
            "model_used": model,
            "reasoning_effort": effort,
            "document": doc.model_dump() if doc else {"filename": pdf_path.name},
            "guardrails": guard.model_dump(),
            "extracted": ext_out,
            "grounding": grd_out,
            "vendor_match": vendor.model_dump(),
            "math_verification": math_ver.model_dump(),
            "po_match": po_match.model_dump(),
            "duplicate_check": dup.model_dump(),
            "rule_checks": [c.model_dump() for c in checks],
            "decision": decision.model_dump(),
            "reason_labels": {r: REASON_LABELS.get(r, r) for r in reasons},
            "stages": history,
            "llm_traces": [t.model_dump() for t in traces],
        }
        db.save_run({
            "run_id": run_id,
            "created_at": result["created_at"],
            "filename": doc.filename if doc else pdf_path.name,
            "file_path": str(pdf_path),
            "file_sha256": doc.file_sha256 if doc else "",
            "is_seeded_history": 0,
            "vendor_id": vendor.vendor_id,
            "vendor_name_extracted": vendor.canonical_name or extracted.vendor_name,
            "invoice_number": extracted.invoice_number,
            "invoice_number_norm": normalize_invoice_id(extracted.invoice_number),
            "invoice_date": extracted.invoice_date,
            "po_number": po_match.po_number,
            "currency": extracted.currency,
            "subtotal_amount": extracted.subtotal,
            "tax_amount": math_ver.computed_tax if math_ver.computed_tax is not None else extracted.tax_amount,
            "total_amount": extracted.total_amount,
            "extraction_method": doc.extraction_method if doc else "digital_text",
            "decision": code,
            "decision_label": label,
            "severity": severity,
            "executive_summary": decision.executive_summary,
            "savings_protected": saved,
            "processing_ms": total_ms,
            "model_used": model,
            "reason_codes_json": json.dumps(reasons),
            "review_status": "PENDING" if code == "HOLD_FOR_REVIEW" else "NOT_REQUIRED",
            "submitted_by": submitted_by,
            "result_json": json.dumps(result, default=str),
        })
        result["review_status"] = "PENDING" if code == "HOLD_FOR_REVIEW" else "NOT_REQUIRED"
        result["submitted_by"] = submitted_by
        yield _sse("completed", result)

    try:
        llm = GroqInvoiceLLM(api_key=api_key_override)

        # ── 1. Intake & file validation ──────────────────────────────────────────
        t0 = time.perf_counter()
        yield emit(_stage("intake", "running", f"Validating {pdf_path.name}…"))
        ok, file_checks = validate_pdf_file(pdf_path)
        guard.file_checks = file_checks
        dur = int((time.perf_counter() - t0) * 1000)
        if not ok:
            failed = next(c for c in file_checks if c["status"] == "FAIL")
            yield emit(_stage("intake", "failed", f"{failed['check']} failed: {failed['detail']}", dur, {"file_checks": file_checks}))
            reasons = ["UNREADABLE_DOCUMENT"]
            expl = {
                "executive_summary": f"{pdf_path.name} is not a readable PDF invoice ({failed['check']}: {failed['detail']}).",
                "reasoning_bullets": [f"{c['check']}: {c['status']} — {c['detail']}" for c in file_checks],
                "recommended_next_action": "Ask the sender for a valid, unencrypted PDF.",
                "communication_draft": None,
            }
            yield from finalize("REJECT_INCOMPLETE", "Rejected — Unreadable Document", "danger", reasons, 0.0, expl, "template")
            return
        yield emit(_stage("intake", "passed", "Valid PDF — opens normally and is within size and page limits", dur, {"file_checks": file_checks}))

        # ── 2. Ingestion & OCR ────────────────────────────────────────────────────
        t0 = time.perf_counter()
        yield emit(_stage("ingest", "running", "Reading the text (using OCR if it is a scan)…"))
        doc = extract_pdf_document(pdf_path)
        dur = int((time.perf_counter() - t0) * 1000)
        if doc.extraction_method == "digital_text":
            summary = f"Digital PDF — text read directly ({doc.page_count} page{'s' if doc.page_count != 1 else ''})"
            status = "passed"
        else:
            summary = (f"Scanned image — straightened and read with OCR "
                       f"({doc.ocr_confidence or 0:.0%} OCR confidence)")
            status = "warning"
        if doc.hidden_text:
            summary += " · ⚠ contains invisible text"
        yield emit(_stage("ingest", status, summary, dur, doc.model_dump()))

        # ── 3. Prompt-injection guardrail ─────────────────────────────────────────
        t0 = time.perf_counter()
        yield emit(_stage("guard", "running", "Scanning document for instructions aimed at the AI…"))
        guard.injection_findings = scan_for_injection(doc.raw_text, doc.hidden_text)
        guard.hidden_text_present = bool(doc.hidden_text)
        if rules.enable_llm_injection_classifier:
            # hidden text first: the classifier input is truncated, and invisible text is the riskiest part
            status_c, rationale, trace = llm.classify_injection(doc.hidden_text + "\n" + doc.raw_text)
            guard.classifier_status = status_c  # type: ignore[assignment]
            guard.classifier_rationale = rationale
            if trace:
                traces.append(trace)
            if status_c == "flagged":
                guard.injection_findings.append(InjectionFinding(layer="llm_classifier", snippet=rationale[:300], rule="safeguard_policy_violation"))
        else:
            guard.classifier_status = "disabled"
        guard.injection_detected = bool(guard.injection_findings)
        hidden_has_injection = any(f.layer == "hidden_text" for f in guard.injection_findings)
        g_checks = [
            RuleCheck(
                rule_id="RULE-GRD-01", rule_name="No hidden instructions to the AI", category="guardrail",
                status="FAIL" if guard.injection_detected else "PASS",
                summary=(
                    f"Found {len(guard.injection_findings)} attempt(s) to instruct the AI, e.g. "
                    f"“{guard.injection_findings[0].snippet.strip('…')[:110].rsplit(' ', 1)[0]}…”. The AI ignores them (document text is "
                    "data, not instructions) and a person must review this invoice."
                    if guard.injection_detected else
                    "No text trying to instruct the AI was found."
                ),
                details={"findings": [f.model_dump() for f in guard.injection_findings],
                         "classifier_status": guard.classifier_status, "classifier_rationale": guard.classifier_rationale},
            ),
            RuleCheck(
                rule_id="RULE-GRD-02", rule_name="No invisible text", category="guardrail",
                status=("FAIL" if hidden_has_injection else "WARN") if doc.hidden_text else "PASS",
                summary=(f"The PDF contains text a person can't see (tiny or near-white font, {len(doc.hidden_text)} characters)"
                         + (" — and it is addressed to the AI." if hidden_has_injection else ".")
                         if doc.hidden_text else "Everything in the PDF is visible to a human reader."),
                details={"hidden_text": doc.hidden_text[:1500]},
            ),
        ]
        checks.extend(g_checks)
        dur = int((time.perf_counter() - t0) * 1000)
        yield emit(_stage("guard", _status_of(g_checks), " | ".join(c.summary for c in g_checks), dur,
                          {**guard.model_dump(), "checks": [c.model_dump() for c in g_checks]}))

        # ── 4. LLM extraction ─────────────────────────────────────────────────────
        t0 = time.perf_counter()
        yield emit(_stage("extract", "running", "The AI is reading the invoice…"))
        try:
            extracted, tr = llm.extract_invoice(doc, model=model, reasoning_effort=effort)
            traces.append(tr)
        except LLMOutputError as exc:
            if exc.trace:
                traces.append(exc.trace)
            dur = int((time.perf_counter() - t0) * 1000)
            checks.append(RuleCheck(rule_id="RULE-EXT-01", rule_name="AI answer in the expected format", category="grounding",
                                    status="FAIL", summary=f"The AI couldn't produce a valid record after a retry ({exc})."))
            yield emit(_stage("extract", "failed", "The AI couldn't read this invoice reliably — sent to a person.", dur))
            expl = _template_explanation("HOLD_FOR_REVIEW", "Held — Exception Review", ["EXTRACTION_FAILED"], extracted,
                                         vendor, checks, "", None)
            yield from finalize("HOLD_FOR_REVIEW", "Held — Exception Review", "warning", ["EXTRACTION_FAILED"], 0.0, expl, "template")
            return
        dur = int((time.perf_counter() - t0) * 1000)
        fb = " · AI was busy, used the faster model" if tr.fallback_used else ""
        tot = f"total {extracted.currency} {extracted.total_amount:,.2f}" if extracted.total_amount is not None else "no total found"
        n = len(extracted.line_items)
        summary = f"Read {n} line item{'s' if n != 1 else ''} · {tot}{fb}"
        if extracted.document_type != "invoice":
            summary += f" · looks like a {extracted.document_type.replace('_', ' ')}"
        if extracted.missing_critical_fields:
            summary += f" · missing: {', '.join(f.replace('_', ' ') for f in extracted.missing_critical_fields)}"
        ext_payload = extracted.model_dump()
        ext_payload["remit_bank_account"] = mask_account(ext_payload.get("remit_bank_account"))
        yield emit(_stage("extract", "warning" if extracted.missing_critical_fields else "passed", summary, dur, ext_payload))

        # ── 5. Schema & grounding validation ─────────────────────────────────────
        t0 = time.perf_counter()
        yield emit(_stage("grounding", "running", "Checking every value the AI read against the PDF…"))
        grounding = ground_invoice(extracted, doc)
        crit_missing = [g for g in grounding if g.status == "not_found" and g.critical]
        minor_missing = [g for g in grounding if g.status == "not_found" and not g.critical]
        verified = [g for g in grounding if g.status == "verified"]

        # Out-of-scope guardrail: is this even an invoice? Two independent opinions — the LLM's reading and
        # deterministic keyword signals. Agreement decides; disagreement goes to a person.
        signals = invoice_signals(doc.raw_text)
        kw_invoice = len(signals) >= 2
        llm_type = extracted.document_type
        type_words = {"credit_note": "a credit note", "purchase_order": "a purchase order", "receipt": "a receipt",
                      "quote": "a quote", "other": "something other than an invoice", "invoice": "an invoice"}
        if llm_type == "invoice" and kw_invoice:
            doc_status, doc_verdict = "PASS", "invoice"
            doc_summary = f"This is an invoice — the AI and the page layout agree ({', '.join(signals[:3])}…)."
        elif llm_type == "invoice":
            doc_status, doc_verdict = "WARN", "invoice"
            doc_summary = "The AI reads this as an invoice, but few invoice phrases were found on the page (possible OCR noise)."
        elif llm_type == "credit_note":
            doc_status, doc_verdict = "FAIL", "credit_note"
            doc_summary = "This is a credit note — it reduces what we owe, so it must not be paid as an invoice."
        elif not kw_invoice:
            doc_status, doc_verdict = "FAIL", "not_invoice"
            doc_summary = (f"This doesn't look like an invoice — the AI reads it as {type_words[llm_type]}, and it has "
                           "none of the usual invoice parts (amount due, bill-to, due date, subtotal…).")
        else:
            doc_status, doc_verdict = "FAIL", "uncertain"
            doc_summary = (f"Unclear: the AI reads it as {type_words[llm_type]}, but the page has invoice parts "
                           f"({', '.join(signals[:4])}). A person should decide.")

        gr_checks = [
            RuleCheck(rule_id="RULE-DOC-01", rule_name="Document is an invoice", category="guardrail",
                      status=doc_status, summary=doc_summary,  # type: ignore[arg-type]
                      details={"llm_document_type": llm_type, "invoice_signals": signals}),
            RuleCheck(rule_id="RULE-EXT-01", rule_name="AI answer in the expected format", category="grounding",
                      status="PASS", summary="The AI's answer had every required field in the right format."),
            RuleCheck(
                rule_id="RULE-GRD-03", rule_name="Every key value found on the PDF", category="grounding",
                status="FAIL" if crit_missing else ("WARN" if minor_missing else "PASS"),
                summary=(
                    (f"Could NOT find on the PDF: {', '.join(_field_label(g.field) for g in crit_missing)} — "
                     "the AI may have misread or invented it. " if crit_missing else "")
                    + (f"Minor values not found: {', '.join(_field_label(g.field) for g in minor_missing)}. " if minor_missing else "")
                    + f"{len(verified)} value{'s' if len(verified) != 1 else ''} confirmed on the document."
                ),
                details={"not_found": [g.model_dump() for g in crit_missing + minor_missing]},
            ),
        ]
        checks.extend(gr_checks)
        dur = int((time.perf_counter() - t0) * 1000)
        grd_payload = []
        for g in grounding:
            gd = g.model_dump()
            if gd["field"] == "remit_bank_account":
                gd["value"] = mask_account(gd["value"])
                gd["evidence"] = "(masked)" if gd.get("evidence") else None
            grd_payload.append(gd)
        gr_summary = doc_summary if doc_status == "FAIL" else gr_checks[2].summary
        yield emit(_stage("grounding", _status_of(gr_checks), gr_summary, dur,
                          {"fields": grd_payload, "checks": [c.model_dump() for c in gr_checks]}))

        if doc_verdict in ("not_invoice", "credit_note", "uncertain"):
            if doc_verdict == "not_invoice":
                code, label, sev, reasons = "REJECT_INCOMPLETE", "Rejected — Not an Invoice", "danger", ["NOT_AN_INVOICE"]
                nxt = "Nothing to pay. If this was sent by mistake, ask the sender for the actual invoice."
            elif doc_verdict == "credit_note":
                code, label, sev, reasons = "HOLD_FOR_REVIEW", "Held — Credit Note", "warning", ["CREDIT_NOTE"]
                nxt = "Apply the credit against the vendor's open balance instead of paying it."
            else:
                code, label, sev, reasons = "HOLD_FOR_REVIEW", "Held — Unclear Document", "warning", ["DOCUMENT_TYPE_UNCERTAIN"]
                nxt = "A person should confirm what this document is before anything is paid."
            expl = {
                "executive_summary": f"{pdf_path.name}: {doc_summary}",
                "reasoning_bullets": [doc_summary, f"AI classification: {llm_type.replace('_', ' ')}",
                                      f"Invoice phrases found: {', '.join(signals) if signals else 'none'}"],
                "recommended_next_action": nxt,
                "communication_draft": None,
            }
            yield from finalize(code, label, sev, reasons, 0.0, expl, "template")
            return

        # ── 6. Vendor & bank verification ────────────────────────────────────────
        t0 = time.perf_counter()
        yield emit(_stage("vendor", "running", "Looking up the vendor and their bank details…"))
        vendors = db.list_vendors()
        vendor, v_rule = resolve_vendor(extracted, vendors, require_approved_vendor=rules.require_approved_vendor)
        vendor_rec = next((v for v in vendors if v["vendor_id"] == vendor.vendor_id), None)
        b_rule = check_bank_details(extracted, vendor, vendor_rec)
        v_checks = [v_rule, b_rule]
        checks.extend(v_checks)
        dur = int((time.perf_counter() - t0) * 1000)
        yield emit(_stage("vendor", _status_of(v_checks), " | ".join(c.summary for c in v_checks), dur,
                          {**vendor.model_dump(), "checks": [c.model_dump() for c in v_checks]}))

        # ── 7. Completeness & math ───────────────────────────────────────────────
        t0 = time.perf_counter()
        yield emit(_stage("math", "running", "Re-adding the line items, tax and total…"))
        math_ver, m_checks = verify_completeness_and_math(extracted, rules)
        checks.extend(m_checks)
        dur = int((time.perf_counter() - t0) * 1000)
        yield emit(_stage("math", _status_of(m_checks), " | ".join(c.summary for c in m_checks), dur,
                          {**math_ver.model_dump(), "checks": [c.model_dump() for c in m_checks]}))

        # ── 8. PO match & tolerance ──────────────────────────────────────────────
        t0 = time.perf_counter()
        yield emit(_stage("po_match", "running", "Finding the purchase order and checking the balance…"))
        pos = db.list_purchase_orders()
        po_match = match_purchase_order(extracted, vendor, doc, pos, db.get_purchase_order, rules)
        p_checks, fin = evaluate_po_and_tolerance(extracted, vendor, po_match, rules)
        checks.extend(p_checks)
        dur = int((time.perf_counter() - t0) * 1000)
        yield emit(_stage("po_match", _status_of(p_checks), " | ".join(c.summary for c in p_checks), dur,
                          {"po_match": po_match.model_dump(), "financial_summary": fin,
                           "checks": [c.model_dump() for c in p_checks]}))

        # ── 9. Duplicate detection ───────────────────────────────────────────────
        t0 = time.perf_counter()
        yield emit(_stage("duplicate", "running", "Comparing with every invoice we have already received…"))
        dup, d_rule = check_duplicates(extracted, vendor, po_match.po_number,
                                       db.find_active_invoices_for_duplicate_check(), rules, doc.file_sha256)
        checks.append(d_rule)
        dur = int((time.perf_counter() - t0) * 1000)
        yield emit(_stage("duplicate", _status_of([d_rule]), d_rule.summary, dur, dup.model_dump()))

        # ── 10. Decision (rules) + explanation (LLM, verified) ────────────────────
        t0 = time.perf_counter()
        yield emit(_stage("decision", "running", "Applying the decision rules and writing the explanation…"))
        inv_total = round(float(extracted.total_amount or 0), 2)
        code, label, severity, saved, reasons = decide(doc, vendor, math_ver, dup, po_match, checks, fin, inv_total)
        fin["savings_protected"] = saved

        erp = None
        if code in ("AUTO_APPROVE", "APPROVE_WITH_NOTE") and po_match.po_data:
            po = po_match.po_data
            pre_tax = math_ver.computed_pre_tax or extracted.subtotal or extracted.total_amount
            tax_amt = math_ver.computed_tax if math_ver.computed_tax is not None else (extracted.tax_amount or 0.0)
            erp = {
                "voucher_id": f"APV-{run_id[-6:]}",
                "posting_status": "READY_FOR_PAYMENT_BATCH",
                "vendor_id": vendor.vendor_id,
                "vendor_name": vendor.canonical_name,
                "invoice_number": extracted.invoice_number,
                "invoice_date": extracted.invoice_date,
                "payment_terms": vendor.payment_terms or "Net 30",
                "po_number": po["po_number"],
                "cost_center": po["cost_center"],
                "gl_account": po.get("gl_account", "6000-General Expense"),
                "currency": extracted.currency,
                "net_amount": round(float(pre_tax or 0.0), 2),
                "tax_amount": round(float(tax_amt or 0.0), 2),
                "gross_amount": inv_total,
                "remit_to": "vendor-master account on file",
                "audit_flags": reasons,
            }
            if extracted.total_amount:
                db.record_po_draw(po["po_number"], float(extracted.total_amount))

        vendor_email = (vendor_rec or {}).get("contact_email") or "vendor-billing@example.com"
        buyer_email = po_match.po_data.get("buyer_email") if po_match.po_data else None
        facts = {
            "decision_code": code,
            "decision_label": label,
            "reasons": {r: REASON_LABELS.get(r, r) for r in reasons},
            "invoice": {
                "vendor": vendor.canonical_name or extracted.vendor_name,
                "invoice_number": extracted.invoice_number,
                "invoice_date": extracted.invoice_date,
                "currency": extracted.currency,
                "total_amount": extracted.total_amount,
                "document_type": doc.extraction_method,
            },
            "po": {"po_number": po_match.po_number, "match_method": po_match.match_method, "rationale": po_match.rationale},
            "financial_summary": fin,
            "checks_failed_or_warned": [{"rule": c.rule_name, "status": c.status, "summary": c.summary}
                                        for c in checks if c.status != "PASS"],
            "checks_passed": [c.rule_name for c in checks if c.status == "PASS"],
            "contacts": {"vendor_billing": vendor_email, "internal_buyer": buyer_email, "ap_lead": AP_LEAD_EMAIL},
        }
        template = _template_explanation(code, label, reasons, extracted, vendor, checks, vendor_email, buyer_email)
        source = "template"
        explanation = template
        try:
            expl_obj, tr_e = llm.explain_decision(facts)
            traces.append(tr_e)
            expl_dict = _clean_llm_text(expl_obj.model_dump())
            bad = unverified_numbers(explanation_prose(expl_dict), json.dumps(facts, default=str, ensure_ascii=False))
            if bad:
                checks.append(RuleCheck(rule_id="RULE-OUT-01", rule_name="Explanation fact-checked", category="guardrail",
                                        status="WARN", summary=(f"The AI's explanation used numbers that aren't in the facts "
                                                                f"({', '.join(bad[:5])}), so it was discarded and a standard explanation used.")))
            else:
                explanation = expl_dict
                if code in ("AUTO_APPROVE", "APPROVE_WITH_NOTE"):
                    explanation["communication_draft"] = None
                elif not explanation.get("communication_draft"):
                    explanation["communication_draft"] = template["communication_draft"]  # holds/rejects always get a draft
                if explanation.get("communication_draft") and any(
                        r in reasons for r in ("BANK_DETAILS_CHANGED", "PROMPT_INJECTION", "HIDDEN_TEXT")):
                    # Fraud signals: the recipient is decided by code, never by the model or the (possibly forged) invoice
                    explanation["communication_draft"]["recipient"] = AP_LEAD_EMAIL # type: ignore
                source = "llm_verified"
                checks.append(RuleCheck(rule_id="RULE-OUT-01", rule_name="Explanation fact-checked", category="guardrail",
                                        status="PASS", summary="Every number in the AI's explanation matches the verified facts."))
        except Exception as exc:  # noqa: BLE001 — explanation is optional; decision already made
            checks.append(RuleCheck(rule_id="RULE-OUT-01", rule_name="Explanation fact-checked", category="guardrail",
                                    status="WARN", summary=f"The AI explanation service was unavailable ({type(exc).__name__}); a standard explanation was used."))

        yield from finalize(code, label, severity, reasons, saved, explanation, source, erp)

    except Exception as exc:  # noqa: BLE001 — never lose an invoice silently
        state["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
        yield _sse("pipeline_error", {"run_id": run_id, "error": state["error"]})
        try:
            expl = {
                "executive_summary": f"Processing stopped because of an error ({type(exc).__name__}). The invoice was sent to a person.",
                "reasoning_bullets": [str(exc)[:300]],
                "recommended_next_action": "Review the document manually or re-run once the issue is resolved.",
                "communication_draft": None,
            }
            yield from finalize("HOLD_FOR_REVIEW", "Held — Processing Error", "warning", ["SYSTEM_ERROR"], 0.0, expl, "template")
        except Exception:  # noqa: BLE001
            pass
