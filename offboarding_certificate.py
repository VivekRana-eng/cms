"""Personalized F13 internship completion certificates."""

from __future__ import annotations

from datetime import date
import html
from io import BytesIO
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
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
CERTIFICATE_TEMPLATE_PATH = BASE_DIR / "templates" / "certificate_completion.html"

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


def generate_unique_certificate_id(
    existing_ids: set[str] | None = None,
    year: int | None = None,
) -> str:
    """Generate a unique F13-{year}-{8-digit-random} certificate ID."""
    cert_year = year or date.today().year
    used = {str(item).strip().upper() for item in (existing_ids or set()) if str(item).strip()}
    for _ in range(1000):
        digits = 10_000_000 + secrets.randbelow(90_000_000)
        candidate = f"F13-{cert_year}-{digits:08d}"
        if candidate.upper() not in used:
            return candidate
    raise RuntimeError("Unable to allocate a unique certificate ID.")


def _find_headless_browser() -> str | None:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        shutil.which("msedge"),
        shutil.which("chrome"),
        shutil.which("chromium"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return str(candidate)
    return None


def render_certificate_html(data: dict[str, Any]) -> str:
    """Render the A4 landscape HTML certificate template with escaped variables."""
    if not CERTIFICATE_TEMPLATE_PATH.exists():
        raise FileNotFoundError(f"Certificate template not found: {CERTIFICATE_TEMPLATE_PATH}")
    template = CERTIFICATE_TEMPLATE_PATH.read_text(encoding="utf-8")

    intern_name = _clean(data.get("intern_name"), "Intern")
    position = _clean(data.get("position"), "Intern")
    start_date_raw = data.get("start_date")
    end_date_raw = data.get("completion_date") or data.get("end_date")
    start_date = _date_text(start_date_raw)
    end_date = _date_text(end_date_raw)
    duration = _clean(data.get("duration")) or _duration(start_date_raw, end_date_raw) or "Not specified"
    reference_id = _clean(data.get("reference_id"), "F13-INT")
    issue_date = _date_text(data.get("issue_date") or date.today().isoformat())
    verification_url = _clean(data.get("verification_url")) or f"https://www.f13.tech/verify/{reference_id}"
    if not (verification_url.startswith("https://") or verification_url.startswith("http://")):
        verification_url = f"https://www.f13.tech/verify/{reference_id}"

    replacements = {
        "{{full_name}}": html.escape(intern_name, quote=True),
        "{{role}}": html.escape(position, quote=True),
        "{{start_date}}": html.escape(start_date, quote=True),
        "{{end_date}}": html.escape(end_date, quote=True),
        "{{duration}}": html.escape(duration, quote=True),
        "{{certificate_id}}": html.escape(reference_id, quote=True),
        "{{verification_url}}": html.escape(verification_url, quote=True),
        "{{issue_date}}": html.escape(issue_date, quote=True),
    }
    rendered = template
    for key, val in replacements.items():
        rendered = rendered.replace(key, val)
    return rendered


def _render_html_to_pdf_edge(html_content: str) -> bytes | None:
    """Render HTML to A4 landscape PDF bytes using headless Edge/Chrome."""
    browser = _find_headless_browser()
    if not browser:
        return None
    try:
        pdf_css = (
            "<style>@page{size:A4 landscape;margin:0;}"
            "html,body{width:297mm;height:210mm;margin:0!important;padding:0!important;"
            "background:#fff!important;min-width:0!important;display:block!important;overflow:hidden!important;}"
            ".certificate{box-shadow:none!important;}</style></head>"
        )
        if "</head>" in html_content:
            html_content = html_content.replace("</head>", pdf_css, 1)
        with tempfile.TemporaryDirectory(prefix="f13_cert_") as tmp_dir:
            tmp_path = Path(tmp_dir)
            html_file = tmp_path / "certificate.html"
            pdf_file = tmp_path / "certificate.pdf"
            user_data_dir = tmp_path / "edge_profile"
            html_file.write_text(html_content, encoding="utf-8")
            cmd = [
                browser,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                f"--user-data-dir={user_data_dir}",
                "--no-pdf-header-footer",
                "--print-to-pdf-no-header",
                f"--print-to-pdf={pdf_file}",
                html_file.resolve().as_uri(),
            ]
            subprocess.run(cmd, check=False, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if pdf_file.exists() and pdf_file.stat().st_size > 0:
                return pdf_file.read_bytes()
    except Exception:
        return None
    return None


def _wrap_png_as_pdf(png_bytes: bytes, data: dict[str, Any]) -> bytes:
    """Wrap a rendered certificate PNG into a single-page A4 landscape PDF."""
    width, height = landscape(A4)
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(width, height), pageCompression=1)
    pdf.setTitle(f"Internship Completion Certificate - {_clean(data.get('intern_name'))}")
    pdf.setAuthor("F13 Technologies")
    pdf.setSubject(f"Certificate {_clean(data.get('reference_id'))}")
    pdf.drawImage(ImageReader(BytesIO(png_bytes)), 0, 0, width=width, height=height, preserveAspectRatio=True, anchor="c")
    pdf.save()
    return buffer.getvalue()


def render_certificate_preview_png(data: dict[str, Any]) -> bytes | None:
    """Render the A4 landscape HTML certificate template to a cropped PNG preview."""
    browser = _find_headless_browser()
    if not browser or not CERTIFICATE_TEMPLATE_PATH.exists():
        return None
    try:
        html_content = render_certificate_html(data)
        crop_css = (
            "<style>html,body{width:297mm;height:210mm;margin:0!important;padding:0!important;"
            "background:#fff!important;min-width:0!important;display:block!important;overflow:hidden!important;}"
            ".certificate{box-shadow:none!important;}</style></head>"
        )
        html_content = html_content.replace("</head>", crop_css, 1)
        with tempfile.TemporaryDirectory(prefix="f13_cert_png_") as tmp_dir:
            tmp_path = Path(tmp_dir)
            html_file = tmp_path / "certificate.html"
            png_file = tmp_path / "certificate.png"
            user_data_dir = tmp_path / "edge_profile"
            html_file.write_text(html_content, encoding="utf-8")
            cmd = [
                browser,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                f"--user-data-dir={user_data_dir}",
                "--hide-scrollbars",
                "--window-size=1123,794",
                f"--screenshot={png_file}",
                html_file.resolve().as_uri(),
            ]
            subprocess.run(cmd, check=False, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if png_file.exists() and png_file.stat().st_size > 0:
                return png_file.read_bytes()
    except Exception:
        return None
    return None


def build_completion_certificate(data: dict[str, Any]) -> bytes:
    """Create an A4 landscape certificate matching the F13 Technologies template."""
    if CERTIFICATE_TEMPLATE_PATH.exists():
        html_content = render_certificate_html(data)
        edge_pdf = _render_html_to_pdf_edge(html_content)
        if edge_pdf:
            return edge_pdf
        preview_png = render_certificate_preview_png(data)
        if preview_png:
            return _wrap_png_as_pdf(preview_png, data)
    return _build_completion_certificate_reportlab(data)


def _build_completion_certificate_reportlab(data: dict[str, Any]) -> bytes:
    """Fallback ReportLab A4 landscape certificate."""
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
