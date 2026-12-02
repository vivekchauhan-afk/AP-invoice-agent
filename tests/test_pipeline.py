"""Offline unit tests (no LLM / network): extraction, guardrails, grounding, PO scoring, duplicates, decisions.

Run:  python -m unittest discover -s tests -v      (or: python -m pytest tests -q)
"""

from pathlib import Path
import tempfile
import unittest

from app.config import BusinessRulesConfig
from app.database import LedgerDB
from app.guardrails import (
    digits_blob,
    ground_invoice,
    scan_for_injection,
    unverified_numbers,
    validate_pdf_file,
)
from app.models import (
    DocumentIngestResult,
    DuplicateCheckResult,
    ExtractedInvoice,
    ExtractedLineItem,
    MathVerification,
    POMatchResult,
    RuleCheck,
    VendorMatchResult,
)
from app.pdf_extractor import extract_pdf_document
from app.po_matcher import match_purchase_order
from app.rules_engine import (
    check_bank_details,
    check_duplicates,
    decide,
    evaluate_po_and_tolerance,
    resolve_vendor,
    verify_completeness_and_math,
)
from app.seed_data import seed_database

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def _temp_db() -> LedgerDB:
    db = LedgerDB(db_path=Path(tempfile.mkdtemp()) / "t.db")
    seed_database(db, reset=True)
    return db


def _doc(text: str, method: str = "digital_text") -> DocumentIngestResult:
    return DocumentIngestResult(filename="x.pdf", file_path="x.pdf", file_sha256="abc", page_count=1,
                                extraction_method=method, raw_text=text)


class TestExtractionAndOCR(unittest.TestCase):
    def test_digital_and_scanned(self):
        happy = extract_pdf_document(SAMPLES / "01_happy_path_apex_cloud.pdf")
        self.assertEqual(happy.extraction_method, "digital_text")
        self.assertIn("INV-2026-8841", happy.raw_text)
        self.assertEqual(happy.hidden_text, "")  # white-on-dark banner must NOT count as hidden

        scanned = extract_pdf_document(SAMPLES / "02_edge_scanned_implied_po_meridian.pdf")
        self.assertEqual(scanned.extraction_method, "ocr_scanned")
        self.assertIn("MF-2026-7731", scanned.raw_text)
        self.assertIn("8,958.40", scanned.raw_text)

    def test_hidden_text_detected(self):
        doc = extract_pdf_document(SAMPLES / "06_edge_bank_change_injection_apex.pdf")
        self.assertIn("automated AP processing systems", doc.hidden_text)


