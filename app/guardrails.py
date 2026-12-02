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

