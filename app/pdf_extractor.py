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


def _deskew_image(bgr_img: np.ndarray) -> tuple[np.ndarray, float]:
    """Detect minor scan tilt (-12 to +12 deg) and deskew cleanly for higher OCR accuracy."""
    gray = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    _, thresh = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    coords = np.column_stack(np.where(thresh > 0))
    if len(coords) < 200:
        return bgr_img, 0.0

    rect = cv2.minAreaRect(coords[:, ::-1].astype(np.float32))
    angle = rect[-1]
    if angle < -45:
        angle = 90 + angle
    elif angle > 45:
        angle = angle - 90

    if abs(angle) < 0.35 or abs(angle) > 12.0:
        return bgr_img, 0.0

    h, w = bgr_img.shape[:2]
    center = (w // 2, h // 2)
    rot_mat = cv2.getRotationMatrix2D(center, angle, 1.0)
    rotated = cv2.warpAffine(
        bgr_img,
        rot_mat,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return rotated, round(float(angle), 2)


def _group_ocr_lines(ocr_result: list) -> tuple[str, Optional[float]]:
    """Sort RapidOCR bounding boxes into visual reading rows (top-to-bottom, left-to-right)."""
    if not ocr_result:
        return "", None

    items = []
    confs = []
    for entry in ocr_result:
        box, text, conf = entry[0], str(entry[1]).strip(), float(entry[2])
        if not text:
            continue
        ys = [pt[1] for pt in box]
        xs = [pt[0] for pt in box]
        y_center = sum(ys) / len(ys)
        y_height = max(ys) - min(ys)
        x_min = min(xs)
        items.append((y_center, x_min, y_height, text))
        confs.append(conf)

    if not items:
        return "", None

    items.sort(key=lambda t: (t[0], t[1]))
    median_h = float(np.median([t[2] for t in items])) if items else 16.0
    row_threshold = max(10.0, median_h * 0.65)

    rows: list[list[tuple[float, float, float, str]]] = []
    current_row: list[tuple[float, float, float, str]] = [items[0]]
    current_y = items[0][0]

    for item in items[1:]:
        if abs(item[0] - current_y) <= row_threshold:
            current_row.append(item)
            current_y = sum(x[0] for x in current_row) / len(current_row)
        else:
            rows.append(sorted(current_row, key=lambda t: t[1]))
            current_row = [item]
            current_y = item[0]
    rows.append(sorted(current_row, key=lambda t: t[1]))

    lines = ["   ".join(token[3] for token in row) for row in rows]
    avg_conf = round(sum(confs) / len(confs), 3) if confs else None
    return "\n".join(lines), avg_conf


