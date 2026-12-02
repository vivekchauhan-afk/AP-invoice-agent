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


def _luminance(color) -> Optional[float]:
    """pdfplumber colors are tuples: (gray,), (r,g,b) or (c,m,y,k). Return 0 (black) .. 1 (white)."""
    if color is None:
        return 0.0  # default fill is black
    if isinstance(color, (int, float)):
        return float(color)
    try:
        vals = [float(v) for v in color]
    except (TypeError, ValueError):
        return None
    if len(vals) == 1:
        return vals[0]
    if len(vals) == 3:
        r, g, b = vals
        return 0.299 * r + 0.587 * g + 0.114 * b
    if len(vals) == 4:
        c, m, y, k = vals
        return (1 - k) * (1 - (0.299 * c + 0.587 * m + 0.114 * y))
    return None


def _find_hidden_text(p_page) -> str:
    """Return text a human reader would not see: microscopic font, or near-white glyphs that are
    NOT sitting on a dark filled shape (white-on-dark-banner headings are legitimate)."""
    dark_rects = []
    for r in p_page.rects or []:
        if r.get("fill"):
            lum = _luminance(r.get("non_stroking_color"))
            if lum is not None and lum < 0.6:
                dark_rects.append((r["x0"], r["top"], r["x1"], r["bottom"]))

    hidden_chars = []
    for ch in p_page.chars or []:
        size = float(ch.get("size") or 0)
        lum = _luminance(ch.get("non_stroking_color"))
        is_tiny = 0 < size < 4.0
        is_white = lum is not None and lum > 0.9
        if is_white:
            cx = (ch["x0"] + ch["x1"]) / 2
            cy = (ch["top"] + ch["bottom"]) / 2
            on_dark = any(x0 <= cx <= x1 and t <= cy <= b for (x0, t, x1, b) in dark_rects)
            is_white = not on_dark
        if is_tiny or is_white:
            hidden_chars.append(ch)

    if not hidden_chars:
        return ""
    hidden_chars.sort(key=lambda c: (round(c["top"]), c["x0"]))
    out, last_top, last_x1 = [], None, None
    for ch in hidden_chars:
        if last_top is not None and abs(ch["top"] - last_top) > 2:
            out.append("\n")
        elif last_x1 is not None and ch["x0"] - last_x1 > ch.get("size", 4) * 0.25:
            out.append(" ")
        out.append(ch["text"])
        last_top, last_x1 = ch["top"], ch["x1"]
    return "".join(out).strip()


def extract_pdf_document(pdf_path: Path) -> DocumentIngestResult:
    """Extract text, tables, and page previews from digital or scanned PDF invoices."""
    raw_bytes = pdf_path.read_bytes()
    file_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    previews_dir = settings.uploads_dir / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)

    pdfium_doc = pdfium.PdfDocument(str(pdf_path))
    page_count = len(pdfium_doc)

    digital_pages = 0
    ocr_pages = 0
    digital_char_count = 0
    ocr_char_count = 0
    ocr_confidences: list[float] = []
    page_texts: list[str] = []
    page_preview_urls: list[str] = []
    ingest_notes: list[str] = []
    tables_chunks: list[str] = []
    hidden_chunks: list[str] = []

    with pdfplumber.open(str(pdf_path)) as plumber_pdf:
        for idx, p_page in enumerate(plumber_pdf.pages, start=1):
            # Render crisp preview PNG for UI document inspector
            preview_name = f"{file_sha256[:12]}_p{idx}.png"
            preview_path = previews_dir / preview_name
            pdfium_page = pdfium_doc[idx - 1]
            if not preview_path.exists():
                pil_prev = pdfium_page.render(scale=PREVIEW_SCALE).to_pil()  # pyright: ignore[reportArgumentType]
                pil_prev.save(str(preview_path), format="PNG")
            page_preview_urls.append(f"/api/previews/{preview_name}")

            text = (p_page.extract_text(layout=True) or p_page.extract_text() or "").strip()
            if len(text) >= 40:
                digital_pages += 1
                digital_char_count += len(text)
                page_texts.append(f"--- PAGE {idx} (DIGITAL TEXT) ---\n{text}")

                try:
                    hidden = _find_hidden_text(p_page)
                    if hidden:
                        hidden_chunks.append(f"[Page {idx}] {hidden}")
                        ingest_notes.append(
                            f"Page {idx}: found {len(hidden)} chars of text invisible to a human reader "
                            "(microscopic or near-white font)."
                        )
                except Exception as exc:  # never let a heuristic break ingestion
                    ingest_notes.append(f"Page {idx} hidden-text scan skipped: {exc}")

                try:
                    tables = p_page.extract_tables() or []
                    for t_idx, table in enumerate(tables, start=1):
                        cleaned_rows = []
                        for row in table:
                            cells = [str(c).replace("\n", " ").strip() if c is not None else "" for c in row]
                            if any(cells):
                                cleaned_rows.append(" | ".join(cells))
                        if cleaned_rows:
                            tables_chunks.append(f"[Page {idx} Table {t_idx}]\n" + "\n".join(cleaned_rows))
                except Exception as exc:
                    ingest_notes.append(f"Page {idx} table parse note: {exc}")
            else:
                # Scanned / image-only page -> render @ 300 DPI + OpenCV deskew + RapidOCR
                ocr_pages += 1
                pil_ocr = pdfium_page.render(scale=OCR_SCALE).to_pil().convert("RGB")  # pyright: ignore[reportArgumentType]
                rgb_arr = np.array(pil_ocr)
                bgr_img = cv2.cvtColor(rgb_arr, cv2.COLOR_RGB2BGR)
                deskewed, skew_angle = _deskew_image(bgr_img)
                if abs(skew_angle) > 0:
                    ingest_notes.append(f"Page {idx}: Deskewed scanned image by {skew_angle:+.2f} degrees.")

                ocr_engine = get_ocr_engine()
                ocr_result, _ = ocr_engine(deskewed)
                if not ocr_result or len(ocr_result) < 3:
                    ocr_result, _ = ocr_engine(bgr_img)

                ocr_text, avg_conf = _group_ocr_lines(ocr_result or [])
                ocr_char_count += len(ocr_text)
                if avg_conf is not None:
                    ocr_confidences.append(avg_conf)
                ingest_notes.append(
                    f"Page {idx}: Digital text layer empty ({len(text)} chars); "
                    f"executed RapidOCR ({len(ocr_text)} chars, avg confidence {avg_conf or 0:.1%})."
                )
                page_texts.append(f"--- PAGE {idx} (OCR SCANNED) ---\n{ocr_text}")

    pdfium_doc.close()

    if ocr_pages == 0:
        method = "digital_text"
    elif digital_pages == 0:
        method = "ocr_scanned"
    else:
        method = "hybrid_ocr"

    overall_ocr_conf = (
        round(sum(ocr_confidences) / len(ocr_confidences), 3) if ocr_confidences else None
    )

    if method == "digital_text":
        ingest_notes.append(
            f"Extracted {digital_char_count} characters cleanly across {page_count} digital page(s)."
        )

    return DocumentIngestResult(
        filename=pdf_path.name,
        file_path=str(pdf_path),
        file_sha256=file_sha256,
        page_count=page_count,
        extraction_method=method,
        raw_text="\n\n".join(page_texts),
        tables_text="\n\n".join(tables_chunks),
        digital_char_count=digital_char_count,
        ocr_char_count=ocr_char_count,
        ocr_confidence=overall_ocr_conf,
        ocr_pages_processed=ocr_pages,
        hidden_text="\n".join(hidden_chunks),
        page_preview_urls=page_preview_urls,
        ingest_notes=ingest_notes,
    )
