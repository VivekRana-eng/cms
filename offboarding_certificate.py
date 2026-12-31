"""Personalized F13 internship completion certificates."""

from __future__ import annotations

from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

BASE_DIR = Path(__file__).resolve().parent
LOGO_PATH = BASE_DIR / "static" / "img" / "f13-logo.png"

NAVY = colors.HexColor("#0d2842")
TEAL = colors.HexColor("#008b7b")
MINT = colors.HexColor("#00a77c")
MUTED = colors.HexColor("#607184")
PANEL_TOP = colors.HexColor("#003d55")
PANEL_MID = colors.HexColor("#008d7e")
PANEL_BOTTOM = colors.HexColor("#00394f")


def _clean(value: Any, fallback: str = "") -> str:
    return " ".join(str(value or fallback).split()).strip()


def _date_text(value: Any) -> str:
    raw = _clean(value)
    if not raw:
        return "Not provided"
    try:
        parsed = date.fromisoformat(raw[:10])
        return parsed.strftime("%d %b %Y")
    except ValueError:
        return raw


def _duration(start_value: Any, end_value: Any) -> str:
    try:
        start = date.fromisoformat(str(start_value)[:10])
        end = date.fromisoformat(str(end_value)[:10])
        days = max(0, (end - start).days + 1)
    except (TypeError, ValueError):
        return ""
    return f"{days} day" + ("s" if days != 1 else "")


def _blend(first: colors.Color, second: colors.Color, ratio: float) -> colors.Color:
    amount = max(0.0, min(1.0, ratio))
    return colors.Color(
        first.red + (second.red - first.red) * amount,
        first.green + (second.green - first.green) * amount,
        first.blue + (second.blue - first.blue) * amount,
    )


def _draw_wrapped(
    pdf: canvas.Canvas,
    text: str,
    x: float,
    y: float,
    max_width: float,
    *,
    font: str = "Helvetica",
    size: float = 13,
    leading: float = 20,
    color: colors.Color = MUTED,
) -> float:
    pdf.setFont(font, size)
    pdf.setFillColor(color)
    line = ""
    for word in text.split():
        candidate = f"{line} {word}".strip()
        if line and pdf.stringWidth(candidate, font, size) > max_width:
            pdf.drawString(x, y, line)
            y -= leading
            line = word
        else:
            line = candidate
    if line:
        pdf.drawString(x, y, line)
        y -= leading
    return y


def build_completion_certificate(data: dict[str, Any]) -> bytes:
    """Create an A4 landscape certificate inspired by the supplied F13 sample."""
    width, height = landscape(A4)
    right_width = 232
    split_x = width - right_width
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(width, height), pageCompression=1)
    pdf.setTitle(f"Internship Completion Certificate - {_clean(data.get('intern_name'))}")
    pdf.setAuthor("F13 Technologies")
    pdf.setSubject(f"Certificate {_clean(data.get('reference_id'))}")

    pdf.setFillColor(colors.white)
    pdf.rect(0, 0, width, height, stroke=0, fill=1)
    pdf.setStrokeColor(colors.HexColor("#dce6e8"))
    pdf.setLineWidth(0.8)
    pdf.rect(1.2, 1.2, width - 2.4, height - 2.4, stroke=1, fill=0)

    # Teal/navy vertical panel mirrors the placement and color balance in the sample.
    strips = 72
    for i in range(strips):
        ratio = i / max(1, strips - 1)
        if ratio < 0.5:
            color = _blend(PANEL_TOP, PANEL_MID, ratio * 2)
        else:
            color = _blend(PANEL_MID, PANEL_BOTTOM, (ratio - 0.5) * 2)
        y = i * height / strips
        pdf.setFillColor(color)
        pdf.rect(split_x, y, right_width + 1, height / strips + 1, stroke=0, fill=1)

    left_x = 40
    content_width = split_x - left_x - 30
    if LOGO_PATH.exists():
        pdf.drawImage(ImageReader(str(LOGO_PATH)), left_x, height - 87, width=151, height=64, preserveAspectRatio=True, mask="auto", anchor="c")
    pdf.setFillColor(colors.HexColor("#0d2842"))
    pdf.setFont("Helvetica-Bold", 8.3)
    pdf.drawString(left_x, height - 103, "F13 TECHNOLOGIES")

    pdf.setFillColor(TEAL)
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawString(left_x, height - 145, "PROUDLY PRESENTED TO")

    intern_name = _clean(data.get("intern_name"), "Intern")
    name_size = 31
    while name_size > 22 and pdf.stringWidth(intern_name, "Helvetica-Bold", name_size) > content_width:
        name_size -= 1
    pdf.setFillColor(NAVY)
    pdf.setFont("Helvetica-Bold", name_size)
    pdf.drawString(left_x, height - 184, intern_name)

    pdf.setFillColor(TEAL)
    pdf.setFont("Helvetica-Bold", 25)
    pdf.drawString(left_x, height - 226, "CERTIFICATE")
    pdf.setFont("Helvetica", 16)
    pdf.drawString(left_x, height - 249, "OF COMPLETION")

    position = _clean(data.get("position"), "Intern")
    department = _clean(data.get("department"), "")
    start_date = _date_text(data.get("start_date"))
    completion_date = _date_text(data.get("completion_date"))
    certificate_text = (
        f"This is to certify that {intern_name} has successfully completed an internship "
        f"at F13 Technologies as a {position}"
    )
    if department:
        certificate_text += f" in the {department} department"
    certificate_text += f" from {start_date} to {completion_date}."
    y = _draw_wrapped(
        pdf,
        certificate_text,
        left_x,
        height - 292,
        content_width - 2,
        font="Helvetica",
        size=12.3,
        leading=19,
        color=MUTED,
    )

    duration = _clean(data.get("duration")) or _duration(data.get("start_date"), data.get("completion_date"))
    if duration:
        y -= 2
        pdf.setFillColor(NAVY)
        pdf.setFont("Helvetica-Bold", 10.3)
        pdf.drawString(left_x, y, f"Internship duration: {duration}")

    pdf.setFillColor(MUTED)
    pdf.setFont("Helvetica", 8.8)
    pdf.drawString(left_x, 34, "F13 Technologies · New Delhi - IN")

    panel_x = split_x + 25
    panel_center = split_x + right_width / 2
    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawCentredString(panel_center, height - 61, "F13 TECHNOLOGIES")
    pdf.setStrokeColor(colors.Color(1, 1, 1, alpha=0.52))
    pdf.line(panel_x, height - 76, width - 25, height - 76)

    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawCentredString(panel_center, height - 112, "CERTIFICATE REFERENCE")
    reference_id = _clean(data.get("reference_id"), "F13-INT")
    pdf.setFont("Helvetica-Bold", 13)
    pdf.drawCentredString(panel_center, height - 136, reference_id)

    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawCentredString(panel_center, height - 183, "ISSUE DATE")
    pdf.setFont("Helvetica", 11)
    pdf.drawCentredString(panel_center, height - 202, _date_text(data.get("issue_date")))

    panel_y = height - 263
    pdf.setStrokeColor(colors.Color(1, 1, 1, alpha=0.68))
    pdf.setLineWidth(0.8)
    pdf.roundRect(panel_x, panel_y - 72, right_width - 50, 96, 9, stroke=1, fill=0)
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawCentredString(panel_center, panel_y + 1, "AUTHORIZED SIGNATORY")
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawCentredString(panel_center, panel_y - 25, _clean(data.get("signatory_name"), "Kartik Kharbanda"))
    pdf.setFont("Helvetica", 9)
    pdf.drawCentredString(panel_center, panel_y - 43, _clean(data.get("signatory_title"), "Co-founder & Director"))
    pdf.setFont("Helvetica", 7.8)
    pdf.drawCentredString(panel_center, 39, "F13 Technologies")
    pdf.save()
    return buffer.getvalue()
