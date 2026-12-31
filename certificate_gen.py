"""F13 Technologies — Internship Completion Certificate PDF & QR Generator.

Faithfully reproduces the official F13 Technologies Certificate of Completion
template (`1323 x 846` / 1.564:1 landscape ratio):
  - Bundled static Google Fonts (Barlow Condensed ExtraLight for recipient name,
    Montserrat for headers/dates/signatory, Open Sans for role & body copy).
  - Real white F13 Technologies logo extracted cleanly from the official template
    (`static/assets/certificate/f13_logo_white.png`).
  - Smooth navy -> deep teal -> bright teal right sidebar gradient.
  - Real scannable circular-dot teal-to-blue QR code with rounded ring finder eyes.
  - Non-fabricated Official Seal & Authorized Signatory slots (auto-embed real
    uploaded transparent PNGs from `static/assets/certificate/` when provided).
"""

from __future__ import annotations

import functools
import io
import math
import secrets
from datetime import date, datetime
from pathlib import Path

from PIL import Image, ImageDraw
import qrcode
from reportlab.lib.colors import Color, HexColor, white
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

BASE_DIR = Path(__file__).resolve().parent
FONTS_DIR = BASE_DIR / "static" / "fonts"
CERT_ASSETS_DIR = BASE_DIR / "static" / "assets" / "certificate"

OFFICIAL_LOGO_WHITE = CERT_ASSETS_DIR / "f13_logo_white.png"
OFFICIAL_SEAL_FILENAME = "official_seal.png"
OFFICIAL_SIGNATURE_FILENAME = "authorized_signature.png"

# Exact brand palette sampled from the official reference certificate
TEAL_HEADER = HexColor("#00897A")
TEAL_DARK = HexColor("#007D6E")
NAVY_ROLE = HexColor("#0E2A47")
SLATE_BODY = HexColor("#1E2E3E")
SLATE_SUB = HexColor("#2A3B4C")
NAME_DARK = HexColor("#0A0D12")
DIVIDER_COLOR = HexColor("#D9E2E8")

# Exact canvas dimensions matching reference ratio 1323:846 (1.564:1)
CERT_PAGE_W = 882.0
CERT_PAGE_H = 564.0
SIDEBAR_RATIO = 0.278  # right gradient panel = 27.8% width

_FONTS_REGISTERED = False


def _ensure_fonts() -> dict[str, str]:
    """Register bundled TTF fonts once; fall back safely to Helvetica if missing."""
    global _FONTS_REGISTERED
    font_map = {
        "name": "BarlowCondensed-200",
        "name_alt": "BarlowCondensed-300",
        "mont_reg": "Montserrat-400",
        "mont_med": "Montserrat-500",
        "mont_semi": "Montserrat-600",
        "mont_bold": "Montserrat-700",
        "mont_xbold": "Montserrat-800",
        "sans_light": "OpenSans-300",
        "sans_reg": "OpenSans-400",
        "sans_semi": "OpenSans-600",
        "sans_bold": "OpenSans-700",
    }
    if not _FONTS_REGISTERED:
        for fname in font_map.values():
            path = FONTS_DIR / f"{fname}.ttf"
            if path.exists():
                try:
                    pdfmetrics.registerFont(TTFont(fname, str(path)))
                except Exception:
                    pass
        _FONTS_REGISTERED = True

    registered = set(pdfmetrics.getRegisteredFontNames())
    fallbacks = {
        "name": "Helvetica",
        "name_alt": "Helvetica",
        "mont_reg": "Helvetica",
        "mont_med": "Helvetica",
        "mont_semi": "Helvetica-Bold",
        "mont_bold": "Helvetica-Bold",
        "mont_xbold": "Helvetica-Bold",
        "sans_light": "Helvetica",
        "sans_reg": "Helvetica",
        "sans_semi": "Helvetica-Bold",
        "sans_bold": "Helvetica-Bold",
    }
    return {k: (v if v in registered else fallbacks[k]) for k, v in font_map.items()}


def normalize_display_name(raw: str | None) -> str:
    """Title-case purely lowercase names (e.g. 'rahul' -> 'Rahul') while keeping mixed case."""
    name = " ".join((raw or "").strip().split())
    if not name:
        return "Intern Name"
    if name.islower():
        return name.title()
    return name


def generate_cert_no(length: int = 7) -> str:
    """Generate a compact lowercase hex certificate ID like '38aad44'."""
    return secrets.token_hex(max(4, (length + 1) // 2))[:length].lower()


def _ordinal(n: int) -> str:
    if 11 <= (n % 100) <= 13:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def format_cert_date(value: str | date | datetime | None) -> str:
    """Format a date like '8th Dec 2026' matching the sample certificate."""
    if not value:
        return format_cert_date(date.today())
    if isinstance(value, datetime):
        dt = value.date()
    elif isinstance(value, date):
        dt = value
    else:
        raw = str(value).strip()[:10]
        try:
            dt = date.fromisoformat(raw)
        except ValueError:
            return str(value).strip()
    return f"{_ordinal(dt.day)} {dt.strftime('%b %Y')}"


def format_short_date(value: str | date | datetime | None) -> str:
    if not value:
        return ""
    if isinstance(value, datetime):
        return value.date().strftime("%d %b %Y")
    if isinstance(value, date):
        return value.strftime("%d %b %Y")
    try:
        return date.fromisoformat(str(value).strip()[:10]).strftime("%d %b %Y")
    except ValueError:
        return str(value).strip()


def compute_duration_text(start_date: str | date | None, end_date: str | date | None) -> str:
    """Calculate human-readable tenure duration from actual DB dates."""
    if not start_date or not end_date:
        return ""
    try:
        s = start_date if isinstance(start_date, date) else date.fromisoformat(str(start_date)[:10])
        e = end_date if isinstance(end_date, date) else date.fromisoformat(str(end_date)[:10])
    except ValueError:
        return ""
    if e < s:
        return ""
    days = (e - s).days
    if days >= 60:
        months = round(days / 30.4375)
        return f"{months} Month{'s' if months != 1 else ''}"
    if days >= 14:
        weeks = round(days / 7)
        return f"{weeks} Week{'s' if weeks != 1 else ''}"
    return f"{days + 1} Day{'s' if (days + 1) != 1 else ''}"


def pronoun_forms(pronoun: str | None) -> dict[str, str]:
    p = (pronoun or "they").strip().lower()
    if p == "he":
        return {"subj": "He", "obj": "him", "poss": "his"}
    if p == "she":
        return {"subj": "She", "obj": "her", "poss": "her"}
    return {"subj": "They", "obj": "them", "poss": "their"}


def article_for(position: str | None) -> str:
    pos = (position or "").strip()
    if not pos:
        return "an"
    return "an" if pos[0].lower() in {"a", "e", "i", "o", "u"} else "a"


def default_certificate_paragraphs(
    *,
    intern_name: str,
    position: str,
    department: str = "",
    start_date: str | date | None = None,
    end_date: str | date | None = None,
    pronoun: str = "they",
) -> tuple[str, str]:
    """Return neutral, factual approved F13 wording matching the sample layout."""
    pr = pronoun_forms(pronoun)
    name_val = normalize_display_name(intern_name)
    pos_clean = (position or "Intern").strip()
    dept_clean = (department or "").strip()
    s_txt = format_short_date(start_date)
    e_txt = format_short_date(end_date)

    dept_clause = f" in the {dept_clean} department" if dept_clean else ""
    date_clause = ""
    if s_txt and e_txt:
        date_clause = f" from {s_txt} to {e_txt}"
    elif e_txt:
        date_clause = f" concluding on {e_txt}"

    p1 = (
        f"This is to certify that {name_val} has successfully completed "
        f"{pr['poss']} internship at F13 Technologies{dept_clause} as {article_for(pos_clean)} "
        f"{pos_clean}{date_clause}."
    )
    p2 = (
        f"We at F13 Technologies have been delighted to have {pr['obj']} as our Intern. "
        f"We thank {pr['obj']} for helping us make changes happen. We wish {pr['obj']} all the "
        f"best for {pr['poss']} future endeavours."
    )
    return p1, p2


def get_certificate_asset_paths() -> dict[str, Path | None]:
    """Return paths to official uploaded seal/signature PNGs if present."""
    seal = CERT_ASSETS_DIR / OFFICIAL_SEAL_FILENAME
    sig = CERT_ASSETS_DIR / OFFICIAL_SIGNATURE_FILENAME
    return {
        "seal": seal if seal.exists() else None,
        "signature": sig if sig.exists() else None,
        "logo_white": OFFICIAL_LOGO_WHITE if OFFICIAL_LOGO_WHITE.exists() else None,
    }


@functools.lru_cache(maxsize=2)
def _make_sidebar_gradient_bytes(width_px: int = 380, height_px: int = 860) -> bytes:
    """Create and cache the navy -> deep teal -> vibrant teal gradient PNG once per process."""
    img = Image.new("RGB", (width_px, height_px))
    px = img.load()
    for y in range(height_px):
        ty = y / max(1, height_px - 1)  # 0 top -> 1 bottom
        for x in range(width_px):
            tx = x / max(1, width_px - 1)  # 0 left -> 1 right
            base_r = int(0 + ty * 3)
            base_g = int(102 * ((1 - ty) ** 1.35) + 22 * ty)
            base_b = int(100 * ((1 - ty) ** 1.15) + 46 * ty)

            dist = math.sqrt(((tx - 0.96) * 0.80) ** 2 + ((ty - 0.14) * 1.45) ** 2)
            glow = max(0.0, 1.0 - dist * 1.25) ** 1.7

            dist2 = math.sqrt(((tx - 0.25) * 0.90) ** 2 + ((ty - 0.05) * 1.8) ** 2)
            glow2 = max(0.0, 1.0 - dist2 * 1.35) ** 2.0 * 0.55

            r = int(min(255, base_r * (1 - glow) + 1 * glow))
            g = int(min(255, base_g * (1 - glow) + 158 * glow + 40 * glow2))
            b = int(min(255, base_b * (1 - glow) + 146 * glow + 42 * glow2))
            px[x, y] = (r, g, b)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def make_styled_qr_png(url: str, size_px: int = 440) -> bytes:
    """Generate a real scannable QR code styled with circular dots & ring eyes like the reference."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=12,
        border=1,
    )
    qr.add_data(url)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    n = len(matrix)

    # Draw at high resolution for crisp anti-aliased dots
    scale = 2
    cell = max(8, (size_px * scale) // n)
    dim = cell * n
    img = Image.new("RGB", (dim, dim), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    # Locate inner QR bounding box (excluding quiet border=1)
    b = 1
    eye_size = 7

    def _in_finder(r: int, c: int) -> bool:
        tl = b <= r < b + eye_size and b <= c < b + eye_size
        tr = b <= r < b + eye_size and n - b - eye_size <= c < n - b
        bl = n - b - eye_size <= r < n - b and b <= c < b + eye_size
        return tl or tr or bl

    # Color interpolation helper (teal top -> ocean blue bottom-left)
    def _dot_color(r: int, c: int) -> tuple[int, int, int]:
        t = (r * 0.7 + (n - 1 - c) * 0.3) / max(1, n - 1)
        cr = int(0 + t * 14)
        cg = int(146 - t * 48)
        cb = int(134 + t * 46)
        return (cr, cg, cb)

    # Draw circular dot data modules
    dot_pad = max(1, int(cell * 0.14))
    for r in range(n):
        for c in range(n):
            if not matrix[r][c] or _in_finder(r, c):
                continue
            x0, y0 = c * cell + dot_pad, r * cell + dot_pad
            x1, y1 = (c + 1) * cell - dot_pad, (r + 1) * cell - dot_pad
            draw.ellipse([x0, y0, x1, y1], fill=_dot_color(r, c))

    # Draw 3 sleek circular ring finder eyes (matching uploaded F13 certificate)
    eyes = [
        (b, b, (0, 142, 128)),                   # top-left teal
        (b, n - b - eye_size, (0, 142, 128)),    # top-right teal
        (n - b - eye_size, b, (10, 108, 178)),   # bottom-left blue
    ]
    for er, ec, color in eyes:
        x0, y0 = ec * cell, er * cell
        x1, y1 = (ec + eye_size) * cell, (er + eye_size) * cell
        ring_w = max(4, int(cell * 0.98))
        draw.ellipse([x0, y0, x1, y1], outline=color, width=ring_w)
        # Inner solid dot (3x3 center)
        in_x0 = (ec + 2) * cell - int(cell * 0.05)
        in_y0 = (er + 2) * cell - int(cell * 0.05)
        in_x1 = (ec + 5) * cell + int(cell * 0.05)
        in_y1 = (er + 5) * cell + int(cell * 0.05)
        draw.ellipse([in_x0, in_y0, in_x1, in_y1], fill=color)

    img = img.resize((size_px, size_px), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _draw_spaced_text(
    c: canvas.Canvas,
    text: str,
    x: float,
    y: float,
    font_name: str,
    font_size: float,
    char_space: float,
    color: Color,
) -> None:
    t = c.beginText(x, y)
    t.setFont(font_name, font_size)
    t.setCharSpace(char_space)
    t.setFillColor(color)
    t.textOut(text)
    c.drawText(t)


def _draw_wrapped_text(
    c: canvas.Canvas,
    text: str,
    x: float,
    y: float,
    max_width: float,
    font_name: str,
    font_size: float,
    leading: float,
    color: Color,
    char_space: float = 0.25,
) -> float:
    """Draw word-wrapped paragraph with crisp tracking and return next baseline y."""
    c.setFont(font_name, font_size)
    words = (text or "").split()
    if not words:
        return y

    def _measure(s: str) -> float:
        return c.stringWidth(s, font_name, font_size) + max(0, len(s) - 1) * char_space

    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        cand = f"{current} {word}"
        if _measure(cand) <= max_width:
            current = cand
        else:
            lines.append(current)
            current = word
    lines.append(current)

    for line in lines:
        _draw_spaced_text(c, line, x, y, font_name, font_size, char_space, color)
        y -= leading
    return y


def generate_certificate_pdf(
    *,
    cert_no: str,
    intern_name: str,
    position: str,
    department: str = "",
    start_date: str | date | None = None,
    end_date: str | date | None = None,
    duration_text: str = "",
    issue_date: str | date | None = None,
    pronoun: str = "they",
    body_paragraph_1: str = "",
    body_paragraph_2: str = "",
    signatory_name: str = "Kartik Kharbanda",
    signatory_title: str = "Co-founder & Director",
    location: str = "New Delhi - IN",
    validation_url: str = "",
    seal_path: Path | None = None,
    signature_path: Path | None = None,
) -> bytes:
    """Render a crisp 1323:846-ratio PDF matching the official F13 Technologies sample."""
    fonts = _ensure_fonts()
    page_w, page_h = CERT_PAGE_W, CERT_PAGE_H
    sidebar_w = page_w * SIDEBAR_RATIO
    main_w = page_w - sidebar_w

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(page_w, page_h))
    display_name = normalize_display_name(intern_name)
    pos_txt = (position or "Intern").strip()

    c.setTitle(f"F13 Certificate of Completion — {display_name} ({cert_no})")
    c.setAuthor("FXIII Enhance Private Limited (F13 Technologies)")
    c.setSubject(f"Internship Completion Certificate — {pos_txt}")

    # 1. Clean pure white left canvas
    c.setFillColor(white)
    c.rect(0, 0, main_w, page_h, stroke=0, fill=1)

    # Subtle vertical divider between canvas & sidebar
    c.setStrokeColor(DIVIDER_COLOR)
    c.setLineWidth(0.8)
    c.line(main_w, 0, main_w, page_h)

    # 2. Right gradient sidebar (cached PNG bytes)
    grad_buf = io.BytesIO(_make_sidebar_gradient_bytes(380, 860))
    c.drawImage(ImageReader(grad_buf), main_w, 0, width=sidebar_w, height=page_h, mask="auto")

    # 3. Exact extracted white F13 Technologies logo
    assets = get_certificate_asset_paths()
    logo_path = assets["logo_white"]
    if logo_path and logo_path.exists():
        logo_w = sidebar_w * 0.72
        logo_h = logo_w * (103.0 / 244.0)
        logo_x = main_w + (sidebar_w - logo_w) / 2
        logo_y = page_h - logo_h - 24
        c.drawImage(
            str(logo_path),
            logo_x,
            logo_y,
            width=logo_w,
            height=logo_h,
            preserveAspectRatio=True,
            mask="auto",
        )
    else:
        c.setFillColor(white)
        c.setFont(fonts["mont_bold"], 22)
        c.drawCentredString(main_w + sidebar_w / 2, page_h - 68, "F13 TECHNOLOGIES")

    # 4. QR Code Card ("SCAN TO VALIDATE")
    qr_target = (validation_url or "").strip() or f"https://www.f13.tech/validator/?cert={cert_no}"
    qr_bytes = make_styled_qr_png(qr_target, size_px=420)
    qr_card_size = sidebar_w * 0.56
    qr_card_x = main_w + (sidebar_w - qr_card_size) / 2
    qr_card_y = 148

    c.setFillColor(Color(1, 1, 1, alpha=0.95))
    c.setFont(fonts["sans_reg"], 10.5)
    c.drawCentredString(main_w + sidebar_w / 2, qr_card_y + qr_card_size + 10, "SCAN TO VALIDATE")

    c.setFillColor(white)
    c.roundRect(qr_card_x, qr_card_y, qr_card_size, qr_card_size, radius=6, stroke=0, fill=1)
    pad = 5
    c.drawImage(
        ImageReader(io.BytesIO(qr_bytes)),
        qr_card_x + pad,
        qr_card_y + pad,
        width=qr_card_size - 2 * pad,
        height=qr_card_size - 2 * pad,
    )

    # 5. Sidebar certificate metadata
    sb_center = main_w + sidebar_w / 2
    c.setFillColor(Color(1, 1, 1, alpha=0.90))
    c.setFont(fonts["sans_reg"], 12.5)
    c.drawCentredString(sb_center, 108, f"Cert no: {cert_no}")

    c.setFillColor(white)
    c.setFont(fonts["mont_bold"], 19)
    c.drawCentredString(sb_center, 66, format_cert_date(issue_date))

    c.setFillColor(Color(1, 1, 1, alpha=0.92))
    c.setFont(fonts["sans_reg"], 14.5)
    c.drawCentredString(sb_center, 28, location or "New Delhi - IN")

    # 6. Left White Canvas — Exact Typography Matching Sample Certificate
    left_x = 46
    content_max_w = main_w - 102

    # "CERTIFICATE" / "OF COMPLETION"
    _draw_spaced_text(c, "CERTIFICATE", left_x, page_h - 46, fonts["mont_bold"], 24.5, 0.8, TEAL_HEADER)
    _draw_spaced_text(c, "OF COMPLETION", left_x, page_h - 76, fonts["mont_reg"], 24.5, 0.6, TEAL_HEADER)

    # "PROUDLY PRESENTED TO"
    _draw_spaced_text(c, "PROUDLY PRESENTED TO", left_x, page_h - 128, fonts["sans_reg"], 11.5, 0.4, SLATE_BODY)

    # Recipient Name — Tall Ultra-Thin Condensed (Barlow Condensed ExtraLight)
    name_size = 64
    while name_size > 34 and c.stringWidth(display_name, fonts["name"], name_size) > content_max_w:
        name_size -= 2
    c.setFillColor(NAME_DARK)
    c.setFont(fonts["name"], name_size)
    c.drawString(left_x - 1, page_h - 190, display_name)

    # Tenure Intro Line
    pr = pronoun_forms(pronoun)
    c.setFillColor(SLATE_SUB)
    c.setFont(fonts["sans_reg"], 11.8)
    c.drawString(
        left_x,
        page_h - 236,
        f"On Successful Completion of {pr['poss']} tenure as {article_for(pos_txt)}",
    )

    # Role / Position — Clean Wide Light Sans (Open Sans Regular, Navy)
    pos_size = 33
    while pos_size > 20 and c.stringWidth(pos_txt, fonts["sans_reg"], pos_size) > content_max_w:
        pos_size -= 2
    _draw_spaced_text(c, pos_txt, left_x, page_h - 273, fonts["sans_reg"], pos_size, 0.4, NAVY_ROLE)

    # Body Paragraphs — Open Sans Regular with clean air & tracking (NO clunky bar!)
    p1_def, p2_def = default_certificate_paragraphs(
        intern_name=display_name,
        position=pos_txt,
        department=department,
        start_date=start_date,
        end_date=end_date,
        pronoun=pronoun,
    )
    p1 = (body_paragraph_1 or "").strip() or p1_def
    p2 = (body_paragraph_2 or "").strip() or p2_def

    cursor_y = page_h - 322
    cursor_y = _draw_wrapped_text(
        c, p1, left_x, cursor_y, content_max_w, fonts["sans_reg"], 11.8, 17.5, SLATE_BODY, char_space=0.22
    )
    cursor_y -= 14
    _draw_wrapped_text(
        c, p2, left_x, cursor_y, content_max_w, fonts["sans_reg"], 11.8, 17.5, SLATE_BODY, char_space=0.22
    )

    # 7. Bottom-left Official Seal Slot (non-fabricated; embeds real PNG when uploaded)
    eff_seal = seal_path or assets["seal"]
    eff_sig = signature_path or assets["signature"]

    seal_cx = left_x + 48
    seal_cy = 68
    seal_r = 44
    if eff_seal and eff_seal.exists():
        c.drawImage(
            str(eff_seal),
            seal_cx - seal_r,
            seal_cy - seal_r,
            width=seal_r * 2,
            height=seal_r * 2,
            preserveAspectRatio=True,
            mask="auto",
        )
    else:
        c.saveState()
        c.setStrokeColor(HexColor("#94A3B8"))
        c.setDash(3, 3)
        c.setLineWidth(1.0)
        c.circle(seal_cx, seal_cy, seal_r, stroke=1, fill=0)
        c.setDash()
        c.setFillColor(HexColor("#64748B"))
        c.setFont(fonts["sans_bold"], 6.6)
        c.drawCentredString(seal_cx, seal_cy + 10, "OFFICIAL SEAL")
        c.setFont(fonts["sans_reg"], 5.8)
        c.drawCentredString(seal_cx, seal_cy, "FXIII ENHANCE PVT. LTD.")
        c.drawCentredString(seal_cx, seal_cy - 10, "Upload PNG in Settings")
        c.restoreState()

    # 8. Bottom-right Authorized Signatory Slot (non-fabricated; embeds real PNG when uploaded)
    sig_cx = main_w - 118
    sig_line_y = 54
    if eff_sig and eff_sig.exists():
        c.drawImage(
            str(eff_sig),
            sig_cx - 68,
            sig_line_y + 2,
            width=136,
            height=52,
            preserveAspectRatio=True,
            anchor="s",
            mask="auto",
        )
    else:
        c.saveState()
        c.setStrokeColor(HexColor("#94A3B8"))
        c.setLineWidth(0.9)
        c.line(sig_cx - 68, sig_line_y + 4, sig_cx + 68, sig_line_y + 4)
        c.setFillColor(HexColor("#94A3B8"))
        c.setFont(fonts["sans_reg"], 7.2)
        c.drawCentredString(sig_cx, sig_line_y + 11, "Authorized Signatory")
        c.restoreState()

    c.setFillColor(TEAL_DARK)
    c.setFont(fonts["mont_bold"], 11.2)
    c.drawCentredString(sig_cx, sig_line_y - 12, signatory_name or "Kartik Kharbanda")
    c.setFillColor(SLATE_SUB)
    c.setFont(fonts["sans_reg"], 9.8)
    c.drawCentredString(sig_cx, sig_line_y - 26, signatory_title or "Co-founder & Director")

    c.showPage()
    c.save()
    return buf.getvalue()
