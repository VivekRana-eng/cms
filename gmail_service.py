"""Gmail Draft (OAuth 2.0) & No-API Gmail Compose fallback for F13CMS onboarding.

- Mode A (Primary when Google OAuth is configured & connected):
  Creates a REAL Gmail draft via `users.drafts.create` (scope: gmail.compose ONLY)
  with actual PDF/image/file attachments. Never auto-sends silently — HR reviews
  and presses Send in Gmail.
- Mode B (Fallback when OAuth client secret or token is not connected):
  Builds a pre-filled `mail.google.com/?view=cm...` compose URL with direct
  clickable links for every selected document & attachment. Never pretends
  files are attached inside a compose URL.
"""

from __future__ import annotations

import base64
import io
import json
import mimetypes
import os
import tempfile
import time
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from config import settings

GMAIL_COMPOSE_SCOPE = "https://www.googleapis.com/auth/gmail.compose"
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_DRAFTS_URL = "https://gmail.googleapis.com/gmail/v1/users/me/drafts"

TOKEN_FILE = (
    Path(tempfile.gettempdir()) / "f13cms_google_token.json"
    if (os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"))
    else Path(__file__).resolve().parent / ".google_token.json"
)


def _load_token_data() -> dict[str, Any] | None:
    try:
        if not TOKEN_FILE.exists():
            return None
        data = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _save_token_data(data: dict[str, Any]) -> None:
    try:
        tmp = TOKEN_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(TOKEN_FILE)
    except OSError:
        return


def disconnect_google_account() -> None:
    """Remove the stored server-side OAuth token."""
    try:
        if TOKEN_FILE.exists():
            TOKEN_FILE.unlink()
    except OSError:
        return


def is_gmail_connected() -> bool:
    """Return True when OAuth is configured and a refresh/access token is stored."""
    if not settings.has_google_oauth:
        return False
    tok = _load_token_data()
    return bool(tok and (tok.get("refresh_token") or tok.get("access_token")))


def get_gmail_connection_status() -> dict[str, Any]:
    """Return safe, non-secret status metadata for the Onboarding header badge."""
    connected = is_gmail_connected()
    return {
        "configured": settings.has_google_oauth,
        "connected": connected,
        "sender_email": settings.gmail_sender_email,
        "mode": "gmail_draft" if connected else "compose_fallback",
    }


def build_google_auth_url(state: str = "") -> str:
    """Build the Google OAuth 2.0 consent screen URL (gmail.compose scope only)."""
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": GMAIL_COMPOSE_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "login_hint": settings.gmail_sender_email,
    }
    if state:
        params["state"] = state
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


def exchange_google_code(code: str) -> dict[str, Any]:
    """Exchange an authorization code for access + refresh tokens and persist server-side."""
    if not settings.has_google_oauth:
        raise RuntimeError("Google OAuth credentials are not configured in .env.")
    with httpx.Client(timeout=15.0) as client:
        resp = client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
        )
    if resp.status_code != 200:
        raise RuntimeError(f"Google token exchange failed ({resp.status_code}).")
    payload = resp.json()
    existing = _load_token_data() or {}
    expires_in = int(payload.get("expires_in") or 3600)
    token_data = {
        "access_token": str(payload.get("access_token") or ""),
        "refresh_token": str(payload.get("refresh_token") or existing.get("refresh_token") or ""),
        "expires_at": int(time.time()) + max(60, expires_in - 60),
        "scope": str(payload.get("scope") or GMAIL_COMPOSE_SCOPE),
    }
    _save_token_data(token_data)
    return token_data


def get_valid_access_token() -> str:
    """Return a valid Google access token, refreshing silently via refresh_token if expired."""
    tok = _load_token_data()
    if not tok:
        raise RuntimeError("Gmail is not connected. Click 'Connect Gmail' first.")
    access_token = str(tok.get("access_token") or "")
    expires_at = int(tok.get("expires_at") or 0)
    if access_token and expires_at > int(time.time()) + 30:
        return access_token
    refresh_token = str(tok.get("refresh_token") or "")
    if not refresh_token:
        raise RuntimeError("Gmail refresh token missing. Please reconnect Gmail.")
    with httpx.Client(timeout=15.0) as client:
        resp = client.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
    if resp.status_code != 200:
        raise RuntimeError(f"Failed to refresh Gmail access token ({resp.status_code}).")
    payload = resp.json()
    expires_in = int(payload.get("expires_in") or 3600)
    tok["access_token"] = str(payload.get("access_token") or "")
    tok["expires_at"] = int(time.time()) + max(60, expires_in - 60)
    _save_token_data(tok)
    return tok["access_token"]


def render_doc_as_pdf_bytes(title: str, body: str) -> tuple[bytes, str, str]:
    """Render an onboarding document as a clean printable PDF (fallback to .txt if ReportLab absent)."""
    safe_stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in (title or "document")).strip("_")[:48] or "document"
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

        buf = io.BytesIO()
        doc = SimpleDocTemplate(
            buf,
            pagesize=A4,
            leftMargin=18 * mm,
            rightMargin=18 * mm,
            topMargin=18 * mm,
            bottomMargin=18 * mm,
            title=title or "Onboarding Document",
        )
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            "F13Title",
            parent=styles["Heading1"],
            fontSize=15,
            leading=20,
            spaceAfter=10,
        )
        body_style = ParagraphStyle(
            "F13Body",
            parent=styles["Normal"],
            fontSize=10.5,
            leading=15,
            spaceAfter=6,
        )
        story: list[Any] = [Paragraph(_xml_escape(title or "Onboarding Document"), title_style), Spacer(1, 6)]
        for raw_line in (body or "").splitlines():
            line = raw_line.strip()
            if not line:
                story.append(Spacer(1, 6))
                continue
            story.append(Paragraph(_xml_escape(line), body_style))
        doc.build(story)
        return buf.getvalue(), f"{safe_stem}.pdf", "application/pdf"
    except Exception:
        return (body or "").encode("utf-8"), f"{safe_stem}.txt", "text/plain"


def _xml_escape(text: str) -> str:
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def build_onboarding_mime_message(
    *,
    to_email: str,
    full_name: str,
    sender_email: str | None = None,
    subject: str = "Welcome to F13 Technologies — Complete Your Onboarding & Sign Documents",
    doc_notes: str = "",
    documents_json: dict[str, Any] | None = None,
    poster_path: Path | None = None,
    extra_attachments: list[tuple[str, bytes, str | None]] | None = None,
    portal_url: str = "",
) -> EmailMessage:
    """Build a clean MIME email containing the intern's onboarding portal link (no PDF attachments)."""
    sender = (sender_email or settings.gmail_sender_email).strip()
    msg = EmailMessage()
    msg["To"] = to_email
    msg["From"] = sender
    msg["Subject"] = subject

    lines = [
        f"Hi {full_name},",
        "",
        "Welcome to F13 Technologies!",
        "Please open your personal onboarding portal using the link below to complete your onboarding:",
    ]
    if portal_url:
        lines.extend([
            "",
            portal_url,
            "",
            "Instructions to complete your onboarding:",
            "1. Open the portal link above (no login required).",
            "2. Review each onboarding document carefully and digitally sign all of them.",
            "3. Upload your required verification documents (ID proof / Aadhaar, PAN, Resume, Photo, etc.).",
            "4. Fill in your personal and emergency contact details.",
            "5. Click 'Send to HR' once everything is complete so our HR team can verify and activate your profile.",
        ])
    if doc_notes:
        lines.extend(["", f"Note from HR: {doc_notes.strip()}"])
    if sent_doc_url:
        label = sent_doc_name or "Additional Document"
        lines.extend(["", f"Extra Attachment ({label}): {sent_doc_url}"])

    lines.extend([
        "",
        f"If you have any questions, reply to {sender}.",
        "",
        "Best regards,",
        f"HR Team — F13 Technologies ({sender})",
    ])
    msg.set_content("\n".join(lines))
    return msg


def create_gmail_draft(msg: EmailMessage) -> dict[str, str]:
    """Create a real Gmail Draft via users.drafts.create (NEVER auto-sends)."""
    access_token = get_valid_access_token()
    raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
    with httpx.Client(timeout=20.0) as client:
        resp = client.post(
            GMAIL_DRAFTS_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            json={"message": {"raw": raw_b64}},
        )
    if resp.status_code not in {200, 201}:
        raise RuntimeError(f"Gmail draft creation failed ({resp.status_code}).")
    data = resp.json()
    draft_id = str(data.get("id") or "")
    message_id = str((data.get("message") or {}).get("id") or draft_id)
    draft_url = f"https://mail.google.com/mail/u/0/#drafts?compose={quote(message_id)}"
    return {
        "draft_id": draft_id,
        "message_id": message_id,
        "draft_url": draft_url,
    }


def build_gmail_compose_url(
    *,
    to_email: str,
    full_name: str,
    base_url: str,
    candidate_id: str = "",
    doc_notes: str = "",
    documents_json: dict[str, Any] | None = None,
    sent_doc_name: str = "",
    sent_doc_url: str = "",
    portal_url: str = "",
    sender_email: str | None = None,
) -> str:
    """Build a Gmail Compose URL containing the intern's onboarding portal link (no PDF attachments)."""
    sender = (sender_email or settings.gmail_sender_email).strip()
    subject = "Welcome to F13 Technologies — Complete Your Onboarding & Sign Documents"

    lines = [
        f"Hi {full_name},",
        "",
        "Welcome to F13 Technologies!",
        "Please open your personal onboarding portal link below to complete your onboarding:",
    ]
    if portal_url:
        lines.extend([
            "",
            portal_url,
            "",
            "Instructions to complete your onboarding:",
            "1. Open the portal link above (no login required).",
            "2. Review each onboarding document carefully and digitally sign all of them.",
            "3. Upload your required verification documents (ID proof / Aadhaar, PAN, Resume, Photo, etc.).",
            "4. Fill in your personal and emergency contact details.",
            "5. Click 'Send to HR' once everything is complete so our HR team can verify and activate your profile.",
        ])
    if doc_notes:
        lines.extend(["", f"Note from HR: {doc_notes.strip()}"])
    if sent_doc_url:
        label = sent_doc_name or "Additional Document"
        lines.extend(["", f"Extra Attachment ({label}): {sent_doc_url}"])

    lines.extend([
        "",
        f"If you have any questions, reply to {sender}.",
        "",
        "Best regards,",
        f"HR Team — F13 Technologies ({sender})",
    ])

    params = {
        "view": "cm",
        "fs": "1",
        "authuser": sender,
        "to": to_email,
        "su": subject,
        "body": "\n".join(lines),
    }
    return f"https://mail.google.com/mail/?{urlencode(params, quote_via=quote)}"
