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


