"""Generate 5 realistic multi-vendor invoice PDFs (1 Happy Path + 4 Edge Cases) for PS-1."""

import io
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas

BASE_DIR = Path(__file__).resolve().parent.parent
SAMPLES_DIR = BASE_DIR / "samples"
SAMPLES_DIR.mkdir(parents=True, exist_ok=True)


def _draw_table(
    c: canvas.Canvas,
    x: float,
    y_top: float,
    col_widths: list[float],
    headers: list[str],
    rows: list[list[str]],
    header_bg=colors.HexColor("#1E293B"),
    row_alt=colors.HexColor("#F8FAFC"),
) -> float:
    row_h = 24
    total_w = sum(col_widths)

    # Header bar
    c.setFillColor(header_bg)
    c.rect(x, y_top - row_h, total_w, row_h, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 9)
    cx = x
    for i, h in enumerate(headers):
        if i >= len(headers) - 2 and i > 0:
            c.drawRightString(cx + col_widths[i] - 8, y_top - 16, h)
        else:
            c.drawString(cx + 8, y_top - 16, h)
        cx += col_widths[i]

    curr_y = y_top - row_h
    for r_idx, row in enumerate(rows):
        curr_y -= row_h
        if r_idx % 2 == 1:
            c.setFillColor(row_alt)
            c.rect(x, curr_y, total_w, row_h, fill=1, stroke=0)
        c.setStrokeColor(colors.HexColor("#E2E8F0"))
        c.line(x, curr_y, x + total_w, curr_y)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica", 9)
        cx = x
        for i, val in enumerate(row):
            if i >= len(headers) - 2 and i > 0:
                c.drawRightString(cx + col_widths[i] - 8, curr_y + 8, val)
            else:
                c.drawString(cx + 8, curr_y + 8, val)
            cx += col_widths[i]
    return curr_y


