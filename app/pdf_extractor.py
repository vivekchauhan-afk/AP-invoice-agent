"""Hybrid PDF extraction: pdfplumber/pypdf for digital PDFs + pypdfium2/OpenCV/RapidOCR for scanned PDFs."""

import hashlib
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import pdfplumber # type: ignore
import pypdfium2 as pdfium # type: ignore
from rapidocr_onnxruntime import RapidOCR # type: ignore

from app.config import settings
from app.models import DocumentIngestResult

_OCR_ENGINE: Optional[RapidOCR] = None

# pypdfium2 render scale = DPI / 72 (PDF units are 1/72 inch). The library documents `scale` as a float, but it
# ships without type hints, so Pylance infers `int` from its default `scale=1`; the ignores below are for that.
PREVIEW_SCALE: float = 150 / 72  # preview image shown in the UI
OCR_SCALE: float = 300 / 72      # 300 DPI is the usual sweet spot for OCR accuracy


def get_ocr_engine() -> RapidOCR:
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


