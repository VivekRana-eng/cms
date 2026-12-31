"""Personalized F13 internship completion certificates."""

from __future__ import annotations

from datetime import date
import base64
import html
from io import BytesIO
from pathlib import Path
import re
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
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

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


_CACHED_TEMPLATE_PNGS: list[bytes] | None = None


def _load_template_pngs() -> list[bytes]:
    """Extract embedded seal and signature PNGs from certificate_completion.html."""
    global _CACHED_TEMPLATE_PNGS
    if _CACHED_TEMPLATE_PNGS is not None:
        return _CACHED_TEMPLATE_PNGS
    result: list[bytes] = []
    try:
        if CERTIFICATE_TEMPLATE_PATH.exists():
            txt = CERTIFICATE_TEMPLATE_PATH.read_text(encoding="utf-8")
            for b64 in re.findall(r"data:image/png;base64,([A-Za-z0-9+/=]+)", txt):
                result.append(base64.b64decode(b64))
    except Exception:
        result = []
    _CACHED_TEMPLATE_PNGS = result
    return result


def _build_completion_certificate_reportlab(data: dict[str, Any]) -> bytes:
    """Pure-Python ReportLab A4 landscape certificate matching the F13 HTML template."""
    width, height = landscape(A4)
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(width, height), pageCompression=1)
    intern_name = _clean(data.get("intern_name"), "Intern")
    position = _clean(data.get("position"), "Intern")
    reference_id = _clean(data.get("reference_id"), "F13-INT")
    start_date = _date_text(data.get("start_date"))
    completion_date = _date_text(data.get("completion_date"))
    duration = _clean(data.get("duration")) or _duration(data.get("start_date"), data.get("completion_date")) or "Completed"
    issue_date_str = _date_text(data.get("issue_date") or date.today().isoformat())
    verification_url = _clean(data.get("verification_url"), f"https://www.f13.tech/verify/{reference_id}")

    pdf.setTitle(f"Internship Completion Certificate - {intern_name}")
    pdf.setAuthor("F13 Technologies")
    pdf.setSubject(f"Certificate {reference_id}")
    pdf.setKeywords("F13-CERT-V2")

    ink = colors.HexColor("#13242a")
    teal = colors.HexColor("#4c979a")
    mid_teal = colors.HexColor("#31777b")
    sub = colors.HexColor("#52676d")
    line_col = colors.HexColor("#d5e4e3")
    ring_col = colors.HexColor("#edf6f5")
    body_col = colors.HexColor("#344b51")
    link_col = colors.HexColor("#286b70")

    # White background
    pdf.setFillColor(colors.white)
    pdf.rect(0, 0, width, height, stroke=0, fill=1)

    # Top-right decorative pale ring
    pdf.saveState()
    pdf.setStrokeColor(ring_col)
    pdf.setLineWidth(17 * mm)
    pdf.circle(width - 20 * mm, height - 17 * mm, 38.5 * mm, stroke=1, fill=0)
    pdf.restoreState()

    # Left 5mm vertical gradient bar
    bar_w = 5 * mm
    strips = 72
    for i in range(strips):
        ratio_from_top = i / max(1, strips - 1)
        if ratio_from_top < 0.57:
            c = _blend(ink, mid_teal, ratio_from_top / 0.57)
        else:
            c = _blend(mid_teal, teal, (ratio_from_top - 0.57) / 0.43)
        y = height - ((i + 1) * height / strips)
        pdf.setFillColor(c)
        pdf.rect(0, y, bar_w, height / strips + 0.8, stroke=0, fill=1)

    left_x = 20 * mm
    right_x = width - 17 * mm

    # Header left
    pdf.setFillColor(teal)
    pdf.setFont("Helvetica-Bold", 8.5)
    pdf.drawString(left_x, height - 16 * mm, "RECOGNITION OF ACHIEVEMENT")
    pdf.setFillColor(ink)
    pdf.setFont("Helvetica-Bold", 28)
    pdf.drawString(left_x, height - 26.5 * mm, "Certificate")
    pdf.setFillColor(teal)
    pdf.setFont("Helvetica", 23.5)
    pdf.drawString(left_x, height - 35.5 * mm, "of Completion")

    # Header right (logo + legal entity)
    if LOGO_PATH.exists():
        pdf.drawImage(
            ImageReader(str(LOGO_PATH)),
            right_x - 33 * mm,
            height - 30 * mm,
            width=33 * mm,
            height=18 * mm,
            preserveAspectRatio=True,
            mask="auto",
            anchor="e",
        )
    pdf.setFillColor(teal)
    pdf.setFont("Helvetica-Bold", 8.5)
    pdf.drawRightString(right_x, height - 34.5 * mm, "FXIII ENHANCE PRIVATE LIMITED")
    pdf.setFillColor(sub)
    pdf.setFont("Helvetica", 7.2)
    pdf.drawRightString(right_x, height - 38.8 * mm, "Regd. Add: 47, Rao Harnath Marg, Kapashera, New Delhi-110037")
    pdf.drawRightString(right_x, height - 42.5 * mm, "CIN: U72900DL2018PTC337917  |  GSTIN: 07AADCF4775B1ZS")
    pdf.drawRightString(right_x, height - 46.2 * mm, "www.f13.tech  |  info@f13.tech")

    # Recipient block
    pdf.setFillColor(sub)
    pdf.setFont("Helvetica-Bold", 7.8)
    pdf.drawString(left_x, height - 58 * mm, "PROUDLY PRESENTED TO")

    max_w = right_x - left_x
    name_size = 38.0
    while name_size > 20 and pdf.stringWidth(intern_name, "Helvetica-Bold", name_size) > max_w:
        name_size -= 1.0
    pdf.setFillColor(ink)
    pdf.setFont("Helvetica-Bold", name_size)
    pdf.drawString(left_x, height - 71.5 * mm, intern_name)

    role_size = 17.0
    while role_size > 11 and pdf.stringWidth(position, "Helvetica-Bold", role_size) > max_w:
        role_size -= 0.5
    pdf.setFillColor(teal)
    pdf.setFont("Helvetica-Bold", role_size)
    pdf.drawString(left_x, height - 80.5 * mm, position)

    # Body paragraph
    copy_style = ParagraphStyle(
        "CertCopy",
        fontName="Helvetica",
        fontSize=11.5,
        leading=18.0,
        textColor=body_col,
    )
    copy_html = (
        f"This is to certify that <b><font color='#13242a'>{html.escape(intern_name)}</font></b> "
        f"has successfully completed their tenure as <b><font color='#13242a'>{html.escape(position)}</font></b> "
        f"at F13 Technologies from <b><font color='#13242a'>{html.escape(start_date)}</font></b> "
        f"to <b><font color='#13242a'>{html.escape(completion_date)}</font></b>. "
        "We appreciate their contributions and wish them continued success in their journey to greater heights."
    )
    para = Paragraph(copy_html, copy_style)
    _, para_h = para.wrap(245 * mm, 60 * mm)
    para.drawOn(pdf, left_x, height - 88 * mm - para_h)

    # Authorisation row (seal + 2 signatures)
    pngs = _load_template_pngs()
    auth_base_y = 33 * mm

    # Seal on left
    if len(pngs) >= 1:
        pdf.drawImage(
            ImageReader(BytesIO(pngs[0])),
            left_x + 1.5 * mm,
            auth_base_y + 4 * mm,
            width=35 * mm,
            height=35 * mm,
            preserveAspectRatio=True,
            mask="auto",
            anchor="c",
        )
    else:
        _draw_seal(pdf, left_x + 19 * mm, auth_base_y + 21 * mm, radius=36)
    pdf.setFillColor(sub)
    pdf.setFont("Helvetica-Bold", 7.2)
    pdf.drawCentredString(left_x + 19 * mm, auth_base_y, "COMPANY SEAL")

    # Signatures on right
    sig2_w = 59 * mm
    sig1_w = 73 * mm
    sig_gap = 11 * mm
    sig2_x = right_x - sig2_w
    sig1_x = sig2_x - sig_gap - sig1_w

    # Signatory 1: Amanpreet Singh
    if len(pngs) >= 2:
        pdf.drawImage(
            ImageReader(BytesIO(pngs[1])),
            sig1_x + 1.5 * mm,
            auth_base_y + 11.5 * mm,
            width=70 * mm,
            height=24 * mm,
            preserveAspectRatio=True,
            mask="auto",
            anchor="s",
        )
    pdf.setStrokeColor(line_col)
    pdf.setLineWidth(0.85)
    pdf.line(sig1_x, auth_base_y + 9.5 * mm, sig1_x + sig1_w, auth_base_y + 9.5 * mm)
    pdf.setFillColor(ink)
    pdf.setFont("Helvetica-Bold", 10.3)
    pdf.drawCentredString(sig1_x + sig1_w / 2, auth_base_y + 4.5 * mm, "Amanpreet Singh")
    pdf.setFillColor(sub)
    pdf.setFont("Helvetica", 8.5)
    pdf.drawCentredString(sig1_x + sig1_w / 2, auth_base_y + 0.5 * mm, "Founder & Director")

    # Signatory 2: Kartik Kharbanda
    if len(pngs) >= 3:
        pdf.drawImage(
            ImageReader(BytesIO(pngs[2])),
            sig2_x + 2.5 * mm,
            auth_base_y + 11.5 * mm,
            width=54 * mm,
            height=21 * mm,
            preserveAspectRatio=True,
            mask="auto",
            anchor="s",
        )
    pdf.setStrokeColor(line_col)
    pdf.setLineWidth(0.85)
    pdf.line(sig2_x, auth_base_y + 9.5 * mm, sig2_x + sig2_w, auth_base_y + 9.5 * mm)
    pdf.setFillColor(ink)
    pdf.setFont("Helvetica-Bold", 10.3)
    pdf.drawCentredString(sig2_x + sig2_w / 2, auth_base_y + 4.5 * mm, "Kartik Kharbanda")
    pdf.setFillColor(sub)
    pdf.setFont("Helvetica", 8.5)
    pdf.drawCentredString(sig2_x + sig2_w / 2, auth_base_y + 0.5 * mm, "Co-Founder & Director")

    # Footer
    footer_line_y = 26 * mm
    pdf.setStrokeColor(line_col)
    pdf.setLineWidth(1.0)
    pdf.line(left_x, footer_line_y, right_x, footer_line_y)

    pdf.setFillColor(teal)
    pdf.setFont("Helvetica-Bold", 7.5)
    pdf.drawString(left_x, footer_line_y - 5.2 * mm, "PERIOD OF ASSOCIATION")
    pdf.setFillColor(ink)
    pdf.setFont("Helvetica-Bold", 11.5)
    pdf.drawString(left_x, footer_line_y - 10.2 * mm, f"{start_date} \u2014 {completion_date}")
    pdf.setFillColor(sub)
    pdf.setFont("Helvetica", 8.5)
    pdf.drawString(left_x, footer_line_y - 14.5 * mm, f"Total duration: {duration}")

    pdf.setFillColor(teal)
    pdf.setFont("Helvetica-Bold", 7.5)
    pdf.drawRightString(right_x, footer_line_y - 5.2 * mm, "CERTIFICATE ID")
    pdf.setFillColor(ink)
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawRightString(right_x, footer_line_y - 9.8 * mm, reference_id)

    pdf.setFillColor(link_col)
    pdf.setFont("Helvetica", 7.5)
    pdf.drawRightString(right_x, footer_line_y - 13.8 * mm, verification_url)
    url_w = pdf.stringWidth(verification_url, "Helvetica", 7.5)
    pdf.setStrokeColor(teal)
    pdf.setLineWidth(0.55)
    pdf.line(right_x - url_w, footer_line_y - 14.4 * mm, right_x, footer_line_y - 14.4 * mm)

    pdf.setFillColor(sub)
    pdf.setFont("Helvetica", 7.2)
    pdf.drawRightString(
        right_x,
        footer_line_y - 18.0 * mm,
        f"Verify certificate online  \u00b7  Issued {issue_date_str}  \u00b7  New Delhi, India",
    )

    pdf.save()
    return buffer.getvalue()
