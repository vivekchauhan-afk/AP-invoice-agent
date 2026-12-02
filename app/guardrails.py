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


