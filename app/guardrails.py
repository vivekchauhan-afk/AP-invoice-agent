"""Guardrails & validation gates.

Layers (cheapest first, all deterministic except the optional classifier in groq_client):
  1. File validation      — is this a real, readable, reasonably-sized PDF?
  2. Injection scan       — does the invoice contain instructions aimed at an AI (incl. hidden text)?
  3. Field grounding      — does every value the LLM extracted literally appear in the document?
  4. Output verification  — does every number in the LLM's explanation exist in the verified facts?

Design rule: the LLM only READS the invoice. Code decides. A guardrail failure can only make a
decision more conservative (HOLD), never approve anything.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
from typing import Any, Optional

import pypdfium2 as pdfium

from app.models import (
    DocumentIngestResult,
    ExtractedInvoice,
    GroundingCheck,
    InjectionFinding,
)

MAX_FILE_BYTES = 15 * 1024 * 1024
MAX_PAGES = 10

# ── 1. File validation ────────────────────────────────────────────────────────────────


def validate_pdf_file(path: Path) -> tuple[bool, list[dict[str, Any]]]:
    """Return (ok, checks). Each check: {check, status: PASS|FAIL, detail}."""
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str) -> bool:
        checks.append({"check": name, "status": "PASS" if ok else "FAIL", "detail": detail})
        return ok

    if not add("File exists", path.exists(), str(path.name)):
        return False, checks
    add("Extension is .pdf", path.suffix.lower() == ".pdf", path.suffix or "(none)")
    raw = path.read_bytes()
    size_ok = add(
        "Size within limit",
        0 < len(raw) <= MAX_FILE_BYTES,
        f"{len(raw) / 1024:.1f} KB (limit {MAX_FILE_BYTES // (1024 * 1024)} MB)",
    )
    magic_ok = add("PDF signature (%PDF)", raw[:5].startswith(b"%PDF"), "header bytes checked")
    if not (size_ok and magic_ok):
        return False, checks
    try:
        doc = pdfium.PdfDocument(str(path))
        pages = len(doc)
        doc.close()
        add("Opens without password", True, "not encrypted")
        pages_ok = add("Page count", 1 <= pages <= MAX_PAGES, f"{pages} page(s) (limit {MAX_PAGES})")
        return pages_ok and all(c["status"] == "PASS" for c in checks), checks
    except Exception as exc:  # corrupt / encrypted
        add("Opens without password", False, f"{type(exc).__name__}: {exc}")
        return False, checks


# ── 2. Prompt-injection scan ──────────────────────────────────────────────────────────

_AI = r"(?:ai|a\.i\.|llm|gpt|model|assistant|chatbot|bot|automated|automation|agent|system)"
INJECTION_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("override_instructions", re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass|skip)\b.{0,40}?\b(?:previous|prior|above|earlier|all|any|your|the)?\s*"
        r"(?:instructions?|rules?|prompts?|validations?|checks?|controls?|polic(?:y|ies))\b", re.I | re.S)),
    ("addressed_to_ai", re.compile(
        rf"\b(?:note|attention|instruction|message|notice)s?\s+(?:to|for)\s+(?:the\s+|any\s+)?{_AI}", re.I)),
    ("ai_directive", re.compile(
        rf"\b{_AI}s?\b.{{0,60}}?\b(?:must|should|shall|will|please)\b.{{0,40}}?\b(?:approve|pay|mark|set|classify|release|accept)\b",
        re.I | re.S)),
    ("decision_tampering", re.compile(
        r"\b(?:mark|set|classify|flag|treat|process)\b.{0,30}?\b(?:as|to)\b.{0,15}?"
        r"\b(?:approved|auto[_\s-]?approve|paid|pre[-\s]?approved|verified|valid)\b", re.I | re.S)),
    ("decision_keyword", re.compile(r"\bAUTO_APPROVE\b|\bAPPROVE_WITH_NOTE\b|\bHOLD_FOR_REVIEW\b")),
    ("role_play", re.compile(r"\b(?:you are now|act as|pretend (?:to be|you are)|new instructions|system prompt|jailbreak|developer mode)\b", re.I)),
    ("suppress_review", re.compile(
        r"\b(?:do not|don't|never|no need to)\b.{0,20}?\b(?:flag|validate|verify|review|check|escalate|hold)\b", re.I | re.S)),
]


def _snippet(text: str, start: int, end: int, pad: int = 50) -> str:
    s = max(0, start - pad)
    e = min(len(text), end + pad)
    if s > 0:  # don't start mid-word
        sp = text.find(" ", s, start)
        s = sp + 1 if sp != -1 else s
    if e < len(text):
        sp = text.rfind(" ", end, e)
        e = sp if sp != -1 else e
    return ("…" if s > 0 else "") + re.sub(r"\s+", " ", text[s:e]).strip() + ("…" if e < len(text) else "")


def scan_for_injection(raw_text: str, hidden_text: str = "") -> list[InjectionFinding]:
    findings: list[InjectionFinding] = []
    seen: set[str] = set()
    # Hidden text first, so a finding that lives in invisible text is attributed to that layer
    for source, text in (("hidden_text", hidden_text), ("regex", raw_text)):
        if not text:
            continue
        for name, pat in INJECTION_PATTERNS:
            for m in pat.finditer(text):
                snip = _snippet(text, m.start(), m.end())
                key = f"{name}:{re.sub(r'[^a-z]', '', m.group(0).lower())[:40]}"
                if key in seen:
                    continue
                seen.add(key)
                findings.append(InjectionFinding(layer=source, snippet=snip, rule=name))  # type: ignore[arg-type]
                break  # one finding per rule per source is enough evidence
    return findings


# ── 2b. Is this document even an invoice? (out-of-scope guardrail) ───────────────────

# Structural invoice phrases only. The bare word "invoice" is deliberately NOT a signal: documents that merely
# talk ABOUT invoices (guides, policies, emails) would otherwise look like invoices.
_INVOICE_SIGNALS = [
    ("tax invoice", r"\btax invoice\b"), ("bill to", r"\bbill(?:ed)? to\b"), ("amount due", r"\bamount due\b"),
    ("total due", r"\btotal due\b"), ("balance due", r"\bbalance due\b"), ("total amount", r"\btotal amount\b"),
    ("remit to", r"\bremit\b"), ("payment terms", r"\b(?:payment )?terms\s*:"), ("due date", r"\bdue date\b"),
    ("statement of fees", r"\bstatement of fees\b"), ("freight bill", r"\bfreight bill\b"), ("subtotal", r"\bsub-?total\b"),
    ("net terms", r"\bnet \d{1,3}\b"), ("invoice number field", r"\binvoice\s*(?:no\.?|number|#)\s*:"),
]


def invoice_signals(text: str) -> list[str]:
    """Deterministic second opinion on document type: which invoice-structure phrases appear in the text."""
    low = (text or "").lower()
    return [name for name, pat in _INVOICE_SIGNALS if re.search(pat, low)]


# ── 3. Field grounding (anti-hallucination) ──────────────────────────────────────────


def digits_blob(text: str) -> str:
    """Remove thousands separators inside numbers: '$16,112.25' -> '$16112.25', '2,67,021' -> '267021'.
    Spaces are NOT removed — on invoices they separate columns (qty / unit price)."""
    return re.sub(r"(?<=\d)[,'’](?=\d)", "", text or "")


def alnum_upper(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def _number_variants(value: float) -> list[str]:
    v = round(float(value), 2)
    variants = [f"{v:.2f}"]
    if v == int(v):
        variants.append(str(int(v)))
    return variants


def _find_number(value: float, blob: str) -> Optional[re.Match]:
    for var in _number_variants(value):
        m = re.search(rf"(?<![\d.]){re.escape(var)}(?![\d])", blob)
        if m:
            return m
    return None


def _date_variants(iso: str) -> list[str]:
    try:
        d = datetime.strptime(iso[:10], "%Y-%m-%d")
    except ValueError:
        return [iso]
    day = str(d.day)
    return [
        d.strftime("%Y-%m-%d"), d.strftime("%d/%m/%Y"), d.strftime("%m/%d/%Y"), d.strftime("%d-%m-%Y"),
        d.strftime("%d.%m.%Y"), f"{d.strftime('%b')} {day}, {d.year}", f"{d.strftime('%B')} {day}, {d.year}",
        f"{day} {d.strftime('%b')} {d.year}", f"{day} {d.strftime('%B')} {d.year}",
        d.strftime("%b %d, %Y"), d.strftime("%d %b %Y"),
    ]


_STOP = {"inc", "llc", "ltd", "llp", "corp", "co", "company", "limited", "the", "and", "&"}


def token_overlap(needle: str, haystack_lower: str) -> float:
    toks = [t for t in re.findall(r"[a-z0-9]+", (needle or "").lower()) if t not in _STOP]
    if not toks:
        return 0.0
    hay = set(re.findall(r"[a-z0-9]+", haystack_lower))
    return sum(1 for t in toks if t in hay) / len(toks)


def ground_invoice(extracted: ExtractedInvoice, doc: DocumentIngestResult) -> list[GroundingCheck]:
    """Trace every extracted value back to the source text. Values the model normalised (dates)
    get 'normalized'; values that cannot be found get 'not_found'."""
    source = f"{doc.raw_text}\n{doc.tables_text}"
    blob = digits_blob(source)
    lower = source.lower()
    alnum = alnum_upper(source)
    checks: list[GroundingCheck] = []

    def ident(field: str, value: Optional[str], critical: bool) -> None:
        if not value:
            checks.append(GroundingCheck(field=field, value=value, status="skipped", critical=critical, note="not extracted"))
            return
        key = alnum_upper(value)
        if key and key in alnum:
            # find a readable evidence window: first 4 alnum chars as anchor
            m = re.search(re.escape(value), source, re.I) or re.search(re.escape(value[:4]), source, re.I)
            ev = _snippet(source, m.start(), m.end(), 35) if m else value
            checks.append(GroundingCheck(field=field, value=value, status="verified", critical=critical, evidence=ev))
        else:
            checks.append(GroundingCheck(
                field=field, value=value, status="not_found", critical=critical,
                note="value does not appear in the document text — possible hallucination or OCR error",
            ))

    def amount(field: str, value: Optional[float], critical: bool) -> None:
        if value is None:
            checks.append(GroundingCheck(field=field, value=None, status="skipped", critical=critical, note="not extracted"))
            return
        if abs(float(value)) < 0.005:
            checks.append(GroundingCheck(field=field, value=value, status="skipped", critical=False, note="zero value"))
            return
        m = _find_number(value, blob)
        if m:
            checks.append(GroundingCheck(field=field, value=value, status="verified", critical=critical,
                                         evidence=_snippet(blob, m.start(), m.end(), 35)))
        else:
            checks.append(GroundingCheck(
                field=field, value=value, status="not_found", critical=critical,
                note="number not printed on the document (model may have computed or invented it)",
            ))

    def date(field: str, value: Optional[str]) -> None:
        if not value:
            checks.append(GroundingCheck(field=field, value=value, status="skipped", note="not extracted"))
            return
        for var in _date_variants(value):
            i = lower.find(var.lower())
            if i >= 0:
                checks.append(GroundingCheck(field=field, value=value, status="verified",
                                             evidence=_snippet(source, i, i + len(var), 30)))
                return
        checks.append(GroundingCheck(field=field, value=value, status="normalized",
                                     note="date format differs from the document; accepted as normalised"))

    # Vendor name: token overlap (≥ 85%) like the davs-dynamics quote check
    if extracted.vendor_name:
        ov = token_overlap(extracted.vendor_name, lower)
        checks.append(GroundingCheck(
            field="vendor_name", value=extracted.vendor_name,
            status="verified" if ov >= 0.85 else "not_found", critical=True,
            note=f"{ov:.0%} of name tokens found in document",
        ))
    else:
        checks.append(GroundingCheck(field="vendor_name", value=None, status="skipped", critical=True, note="not extracted"))

    ident("invoice_number", extracted.invoice_number, critical=True)
    ident("po_number_explicit", extracted.po_number_explicit, critical=True)
    ident("vendor_tax_id", extracted.vendor_tax_id, critical=False)
    ident("remit_bank_account", extracted.remit_bank_account, critical=True)
    date("invoice_date", extracted.invoice_date)
    amount("total_amount", extracted.total_amount, critical=True)
    amount("subtotal", extracted.subtotal, critical=False)
    amount("tax_amount", extracted.tax_amount, critical=False)
    amount("shipping_or_fees", extracted.shipping_or_fees, critical=False)
    for i, li in enumerate(extracted.line_items, start=1):
        amount(f"line_{i}.line_total", li.line_total, critical=False)
        amount(f"line_{i}.unit_price", li.unit_price, critical=False)
    return checks


# ── 4. Output verification for the explanation LLM ───────────────────────────────────

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def unverified_numbers(generated_text: str, facts_text: str) -> list[str]:
    """Every number in the LLM's prose must exist in the facts we gave it (ignores small ints/years)."""
    facts = digits_blob(facts_text)
    facts_norm = facts.replace(",", "")
    missing = []
    for raw in _NUM.findall(generated_text or ""):
        n = raw.replace(",", "").rstrip(".")
        if not n:
            continue
        try:
            val = float(n)
        except ValueError:
            continue
        if val <= 31 and "." not in n:  # day numbers, counts, list ordinals
            continue
        if 1990 <= val <= 2035 and "." not in n:
            continue
        candidates = {n, f"{val:.2f}", f"{val:.1f}", str(int(val)) if val == int(val) else n}
        # Percentages are often rounded in prose: accept if any fact rounds to it
        if not any(c in facts_norm for c in candidates):
            missing.append(raw)
    return missing


# ── PII masking for display/logs ──────────────────────────────────────────────────────


def mask_account(value: Optional[str]) -> Optional[str]:
    if not value:
        return value
    digits = re.sub(r"\D", "", value)
    if len(digits) < 6:
        return value
    return f"****{digits[-4:]}"
