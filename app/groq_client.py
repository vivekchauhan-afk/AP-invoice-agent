"""Groq client for OpenAI GPT-OSS models.

Responsibilities (and limits) of the LLM in this system:
  • extract_invoice      — READ the invoice into a strict schema          (gpt-oss-120b)
  • classify_injection   — second-layer prompt-injection classifier        (gpt-oss-safeguard-20b)
  • explain_decision     — write plain-English prose for a decision that   (gpt-oss-20b)
                           deterministic code has ALREADY made
The LLM never decides, never matches POs, and never does arithmetic that matters.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Optional, Type

from groq import APIConnectionError, APIStatusError, BadRequestError, Groq, RateLimitError
from pydantic import BaseModel, ValidationError

from app.config import settings
from app.models import DocumentIngestResult, ExtractedInvoice, LLMCallTrace, LLMExplanation

MAX_SHORT_WAIT = 15.0  # seconds we are willing to wait on a 429 before switching model


class LLMOutputError(RuntimeError):
    """The model could not produce output that satisfies the contract (after a retry)."""

    def __init__(self, message: str, trace: Optional[LLMCallTrace] = None):
        super().__init__(message)
        self.trace = trace


INVOICE_EXTRACTION_SCHEMA = {
    "name": "invoice_extraction",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "document_type": {
                "type": "string",
                "enum": ["invoice", "credit_note", "purchase_order", "receipt", "quote", "other"],
            },
            "vendor_name": {"type": ["string", "null"]},
            "vendor_tax_id": {"type": ["string", "null"]},
            "vendor_address": {"type": ["string", "null"]},
            "invoice_number": {"type": ["string", "null"]},
            "invoice_date": {"type": ["string", "null"]},
            "due_date": {"type": ["string", "null"]},
            "currency": {"type": "string"},
            "po_number_explicit": {"type": ["string", "null"]},
            "po_reference_clues": {"type": "array", "items": {"type": "string"}},
            "line_items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "description": {"type": "string"},
                        "quantity": {"type": ["number", "null"]},
                        "unit_price": {"type": ["number", "null"]},
                        "line_total": {"type": ["number", "null"]},
                        "is_bundled": {"type": "boolean"},
                        "tax_included_in_line": {"type": "boolean"},
                    },
                    "required": ["description", "quantity", "unit_price", "line_total", "is_bundled", "tax_included_in_line"],
                    "additionalProperties": False,
                },
            },
            "subtotal": {"type": ["number", "null"]},
            "tax_amount": {"type": ["number", "null"]},
            "tax_rate_percent": {"type": ["number", "null"]},
            "tax_treatment": {"type": "string", "enum": ["separated", "embedded", "exempt_or_zero", "unclear"]},
            "shipping_or_fees": {"type": ["number", "null"]},
            "total_amount": {"type": ["number", "null"]},
            "payment_terms": {"type": ["string", "null"]},
            "remit_bank_name": {"type": ["string", "null"]},
            "remit_bank_account": {"type": ["string", "null"]},
            "missing_critical_fields": {"type": "array", "items": {"type": "string"}},
            "extraction_notes": {"type": "array", "items": {"type": "string"}},
            "extraction_confidence": {"type": "number"},
        },
        "required": [
            "document_type", "vendor_name", "vendor_tax_id", "vendor_address", "invoice_number", "invoice_date", "due_date",
            "currency", "po_number_explicit", "po_reference_clues", "line_items", "subtotal", "tax_amount",
            "tax_rate_percent", "tax_treatment", "shipping_or_fees", "total_amount", "payment_terms",
            "remit_bank_name", "remit_bank_account", "missing_critical_fields", "extraction_notes",
            "extraction_confidence",
        ],
        "additionalProperties": False,
    },
}

EXPLANATION_SCHEMA = {
    "name": "decision_explanation",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "executive_summary": {"type": "string"},
            "reasoning_bullets": {"type": "array", "items": {"type": "string"}},
            "recommended_next_action": {"type": "string"},
            "communication_draft": {
                "type": ["object", "null"],
                "properties": {
                    "recipient": {"type": "string"},
                    "subject": {"type": "string"},
                    "body": {"type": "string"},
                },
                "required": ["recipient", "subject", "body"],
                "additionalProperties": False,
            },
        },
        "required": ["executive_summary", "reasoning_bullets", "recommended_next_action", "communication_draft"],
        "additionalProperties": False,
    },
}

