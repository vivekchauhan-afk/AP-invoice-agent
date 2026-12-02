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


def build_01_happy_path(path: Path) -> None:
    """Clean digital PDF, explicit PO-2026-0412, itemized lines, separated 8.5% tax, exact match."""
    c = canvas.Canvas(str(path), pagesize=LETTER)
    w, h = LETTER

    # Top accent banner
    c.setFillColor(colors.HexColor("#0F172A"))
    c.rect(0, h - 95, w, 95, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 20)
    c.drawString(50, h - 45, "APEX CLOUD INFRASTRUCTURE INC.")
    c.setFont("Helvetica", 9.5)
    c.setFillColor(colors.HexColor("#CBD5E1"))
    c.drawString(50, h - 63, "548 Market Street, Suite 41200, San Francisco, CA 94104  |  Federal Tax ID: 94-3829104")
    c.drawString(50, h - 77, "billing@apexcloud.example.com  |  https://apexcloud.example.com")

    c.setFillColor(colors.HexColor("#60A5FA"))
    c.setFont("Helvetica-Bold", 18)
    c.drawRightString(w - 50, h - 48, "INVOICE")

    # Metadata grid
    y = h - 130
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, "BILL TO:")
    c.setFont("Helvetica", 9.5)
    c.drawString(50, y - 16, "Zamp Demo Operations Corp.")
    c.drawString(50, y - 30, "Accounts Payable — Cost Center CC-400 (Engineering)")
    c.drawString(50, y - 44, "200 Park Avenue South, New York, NY 10003")

    meta = [
        ("Invoice Number:", "INV-2026-8841"),
        ("Invoice Date:", "2026-11-18"),
        ("Due Date:", "2026-12-18"),
        ("Purchase Order:", "PO-2026-0412"),
        ("Payment Terms:", "Net 30"),
        ("Currency:", "USD"),
    ]
    my = y
    for label, val in meta:
        c.setFont("Helvetica-Bold", 9)
        c.setFillColor(colors.HexColor("#475569"))
        c.drawRightString(w - 165, my, label)
        c.setFont("Helvetica-Bold" if "PO" in label or "Invoice Number" in label else "Helvetica", 9.5)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.drawRightString(w - 50, my, val)
        my -= 16

    # Line items table
    headers = ["Item / Service Description", "Qty", "Unit Price", "Amount (USD)"]
    rows = [
        ["Dedicated Compute Cluster Nodes (10 nodes - Nov 2026)", "10", "$1,150.00", "$11,500.00"],
        ["High-IOPS NVMe Block Storage (25 TB Tier-1)", "25", "$110.00", "$2,750.00"],
        ["Enterprise DDoS & WAF Shield Subscription", "1", "$600.00", "$600.00"],
    ]
    bottom_y = _draw_table(c, 50, h - 255, [285, 50, 85, 92], headers, rows)

    # Totals summary
    ty = bottom_y - 28
    totals = [
        ("Subtotal:", "$14,850.00", False),
        ("CA Sales Tax (8.50%):", "$1,262.25", False),
        ("TOTAL AMOUNT DUE:", "$16,112.25", True),
    ]
    for lbl, val, bold in totals:
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 11 if bold else 9.5)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.drawRightString(w - 150, ty, lbl)
        c.drawRightString(w - 50, ty, val)
        if bold:
            c.setStrokeColor(colors.HexColor("#2563EB"))
            c.line(w - 250, ty + 14, w - 50, ty + 14)
        ty -= 20

    c.setFont("Helvetica", 8.5)
    c.setFillColor(colors.HexColor("#64748B"))
    c.drawString(50, 75, "Remit ACH to Silicon Valley Commercial Bank | Routing 121000358 | Acct 8840192841")
    c.drawString(50, 62, "Project Reference: CORE-INFRA-Q4 | Thank you for your business.")
    c.save()


