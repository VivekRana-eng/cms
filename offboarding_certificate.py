"""Personalized F13 internship completion certificates."""

from __future__ import annotations

from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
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


def _draw_seal(pdf: canvas.Canvas, cx: float, cy: float, radius: float = 40) -> None:
    """Draw a clean vector F13 Technologies circular seal at (cx, cy)."""
    pdf.saveState()
    pdf.setStrokeColor(NAVY)
    pdf.setLineWidth(1.6)
    pdf.circle(cx, cy, radius, stroke=1, fill=0)
    pdf.setLineWidth(0.8)
    pdf.circle(cx, cy, radius - 4, stroke=1, fill=0)
    pdf.setStrokeColor(TEAL)
    pdf.circle(cx, cy, radius - 14, stroke=1, fill=0)
    pdf.setFillColor(NAVY)
    pdf.setFont("Helvetica-Bold", 6.5)
    pdf.drawCentredString(cx, cy + radius - 12, "FXIII ENHANCE PVT. LTD.")
    pdf.drawCentredString(cx, cy - radius + 7, "F13 TECHNOLOGIES")
    pdf.setFillColor(TEAL)
    pdf.setFont("Helvetica-Bold", 13)
    pdf.drawCentredString(cx, cy - 3, "F13")
    pdf.setFont("Helvetica", 5.5)
    pdf.setFillColor(NAVY)
    pdf.drawCentredString(cx, cy - 12, "NEW DELHI")
    pdf.restoreState()


def _draw_signature(pdf: canvas.Canvas, cx: float, base_y: float, name: str, title: str) -> None:
    """Draw an authorized signatory flourish + name/title."""
    pdf.saveState()
    pdf.setStrokeColor(colors.HexColor("#1e293b"))
    pdf.setLineWidth(1.4)
    p = pdf.beginPath()
    p.moveTo(cx - 34, base_y + 24)
    p.curveTo(cx - 26, base_y + 44, cx - 22, base_y + 18, cx - 14, base_y + 32)
    p.curveTo(cx - 6, base_y + 42, cx - 2, base_y + 20, cx + 8, base_y + 30)
    p.curveTo(cx + 16, base_y + 38, cx + 22, base_y + 24, cx + 36, base_y + 28)
    pdf.drawPath(p, stroke=1, fill=0)
    pdf.setFillColor(TEAL)
    pdf.setFont("Helvetica-Bold", 10.5)
    pdf.drawCentredString(cx, base_y + 10, name)
    pdf.setFont("Helvetica", 9.5)
    pdf.drawCentredString(cx, base_y - 3, title)
    pdf.restoreState()


def build_completion_certificate(data: dict[str, Any]) -> bytes:
    """Create an A4 landscape certificate matching the F13 Technologies sample."""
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

    # Teal/navy vertical panel on the right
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

    left_x = 42
    content_width = split_x - left_x - 32

    pdf.setFillColor(TEAL)
    pdf.setFont("Helvetica-Bold", 24)
    pdf.drawString(left_x, height - 72, "CERTIFICATE")
    pdf.setFont("Helvetica", 22)
    pdf.drawString(left_x, height - 98, "OF COMPLETION")

    pdf.setFillColor(MUTED)
    pdf.setFont("Helvetica-Bold", 9.5)
    pdf.drawString(left_x, height - 140, "PROUDLY PRESENTED TO")

    intern_name = _clean(data.get("intern_name"), "Intern")
    name_size = 34
    while name_size > 22 and pdf.stringWidth(intern_name, "Helvetica-Bold", name_size) > content_width:
        name_size -= 1
    pdf.setFillColor(NAVY)
    pdf.setFont("Helvetica-Bold", name_size)
    pdf.drawString(left_x, height - 178, intern_name)

    position = _clean(data.get("position"), "Intern")
    department = _clean(data.get("department"), "")
    start_date = _date_text(data.get("start_date"))
    completion_date = _date_text(data.get("completion_date"))

    pdf.setFillColor(MUTED)
    pdf.setFont("Helvetica", 11.5)
    pdf.drawString(left_x, height - 218, "On Successful Completion of tenure as")

    role_size = 24
    while role_size > 16 and pdf.stringWidth(position, "Helvetica-Bold", role_size) > content_width:
        role_size -= 1
    pdf.setFillColor(NAVY)
    pdf.setFont("Helvetica-Bold", role_size)
    pdf.drawString(left_x, height - 248, position)

    certificate_text = (
        f"This is to certify that {intern_name} has successfully completed an internship "
        f"at F13 Technologies as a {position}"
    )
    if department:
        certificate_text += f" in the {department} department"
    certificate_text += (
        f" from {start_date} to {completion_date}. "
        "We at F13 Technologies have been delighted to have them as our Intern. "
        "We thank them for helping us make changes happen and wish them all the best for future endeavours."
    )
    y = _draw_wrapped(
        pdf,
        certificate_text,
        left_x,
        height - 288,
        content_width - 2,
        font="Helvetica",
        size=12,
        leading=18.5,
        color=MUTED,
    )

    duration = _clean(data.get("duration")) or _duration(data.get("start_date"), data.get("completion_date"))
    if duration:
        y -= 2
        pdf.setFillColor(NAVY)
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawString(left_x, y, f"Internship duration: {duration}")

    _draw_seal(pdf, left_x + 48, 76, radius=38)
    _draw_signature(
        pdf,
        split_x - 135,
        56,
        _clean(data.get("signatory_name"), "Kartik Kharbanda"),
        _clean(data.get("signatory_title"), "Co-founder & Director"),
    )

    # Right teal/navy panel content
    panel_center = split_x + right_width / 2
    if LOGO_PATH.exists():
        pdf.drawImage(
            ImageReader(str(LOGO_PATH)),
            panel_center - 68,
            height - 104,
            width=136,
            height=58,
            preserveAspectRatio=True,
            mask="auto",
            anchor="c",
        )
    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica-Bold", 8.5)
    pdf.drawCentredString(panel_center, height - 118, "FXIII ENHANCE PRIVATE LIMITED")

    reference_id = _clean(data.get("reference_id"), "F13-INT")
    issue_date_str = _date_text(data.get("issue_date"))

    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica", 9)
    pdf.drawCentredString(panel_center, height - 246, "SCAN TO VALIDATE")

    qr_size = 112
    qr_x = panel_center - qr_size / 2
    qr_y = height - 366
    pdf.setFillColor(colors.white)
    pdf.roundRect(qr_x - 6, qr_y - 6, qr_size + 12, qr_size + 12, 4, stroke=0, fill=1)
    qr_payload = f"F13 Technologies | {reference_id} | {intern_name} | {position} | {issue_date_str}"
    qr_widget = QrCodeWidget(qr_payload, barFillColor=PANEL_MID, barBorder=0)
    bounds = qr_widget.getBounds()
    w = bounds[2] - bounds[0]
    h = bounds[3] - bounds[1]
    d = Drawing(qr_size, qr_size, transform=[qr_size / w, 0, 0, qr_size / h, 0, 0])
    d.add(qr_widget)
    renderPDF.draw(d, pdf, qr_x, qr_y)

    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica", 10.5)
    pdf.drawCentredString(panel_center, qr_y - 28, f"Cert no: {reference_id}")
    pdf.setFont("Helvetica-Bold", 15)
    pdf.drawCentredString(panel_center, qr_y - 54, issue_date_str)
    pdf.setFont("Helvetica", 12)
    pdf.drawCentredString(panel_center, 40, "New Delhi - IN")

    pdf.save()
    return buffer.getvalue()
