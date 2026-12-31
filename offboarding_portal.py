"""Self-service intern offboarding signing portal state, email, and helpers."""

from __future__ import annotations

import json
import os
import re
import secrets
import smtplib
import tempfile
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from jinja2 import Environment, FileSystemLoader, select_autoescape

from config import settings
from offboarding_docs import (
    OFFBOARDING_DOC_TEMPLATES,
    build_offboarding_documents,
    render_offboarding_doc_body,
    OFFBOARDING_DOC_MAP,
)

_BASE_OFFBOARDING_DIR = (
    Path(tempfile.gettempdir()) / "f13cms_offboarding_portal"
    if (os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"))
    else Path(__file__).resolve().parent / "onboarding_documents" / ".offboarding_portal_state"
)


def _ensure_dir() -> bool:
    try:
        _BASE_OFFBOARDING_DIR.mkdir(parents=True, exist_ok=True)
        return True
    except OSError:
        return False


def _safe_token(token: str) -> str:
    clean = (token or "").strip()
    if not clean or not re.fullmatch(r"[A-Za-z0-9_\-]{12,128}", clean):
        return ""
    return clean


def _state_path(token: str) -> Path | None:
    safe = _safe_token(token)
    if not safe or not _ensure_dir():
        return None
    return _BASE_OFFBOARDING_DIR / f"{safe}.json"


def _cert_pdf_path(token: str) -> Path | None:
    safe = _safe_token(token)
    if not safe or not _ensure_dir():
        return None
    return _BASE_OFFBOARDING_DIR / f"{safe}_certificate.pdf"


def save_offboarding_certificate_pdf(token: str, pdf_bytes: bytes) -> bool:
    path = _cert_pdf_path(token)
    if path is None:
        return False
    try:
        path.write_bytes(pdf_bytes)
        return True
    except OSError:
        return False


def load_offboarding_certificate_pdf(token: str) -> bytes | None:
    path = _cert_pdf_path(token)
    if path is None or not path.exists():
        return None
    try:
        return path.read_bytes()
    except OSError:
        return None


def generate_offboarding_token() -> str:
    return secrets.token_urlsafe(24)


def save_offboarding_portal_state(token: str, state: dict[str, Any]) -> None:
    try:
        path = _state_path(token)
        if path is None:
            return
        payload = dict(state)
        payload["portal_token"] = token
        payload["updated_at"] = datetime.now(timezone.utc).isoformat()
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        return


def load_offboarding_portal_state(token: str) -> dict[str, Any] | None:
    try:
        path = _state_path(token)
        if path is None or not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def list_all_offboarding_portals() -> list[dict[str, Any]]:
    if not _ensure_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in _BASE_OFFBOARDING_DIR.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                items.append(data)
        except (OSError, ValueError):
            continue
    return items


def find_offboarding_portal(
    *, candidate_id: str = "", request_id: str = ""
) -> dict[str, Any] | None:
    cid = (candidate_id or "").strip()
    rid = (request_id or "").strip()
    if not cid and not rid:
        return None
    matches: list[dict[str, Any]] = []
    for item in list_all_offboarding_portals():
        if rid and str(item.get("request_id") or "") == rid:
            matches.append(item)
        elif cid and str(item.get("candidate_id") or "") == cid:
            matches.append(item)
    if not matches:
        return None
    matches.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)
    return matches[0]


def get_offboarding_portal_progress(state: dict[str, Any] | None) -> dict[str, Any]:
    docs = (state or {}).get("documents_json") or {}
    items = docs.get("items") if isinstance(docs.get("items"), dict) else {}
    sigs = docs.get("signatures") if isinstance(docs.get("signatures"), dict) else {}
    total_docs = len(items) or len(OFFBOARDING_DOC_TEMPLATES)
    signed_count = sum(
        1 for k in items if isinstance(sigs.get(k), dict) and sigs[k].get("signed_name")
    )
    submitted = bool(docs.get("submitted"))
    cert_info = (state or {}).get("certificate_info") if isinstance((state or {}).get("certificate_info"), dict) else {}
    tok = str((state or {}).get("portal_token") or "")
    cert_exists = bool(cert_info.get("reference_id")) and bool(_cert_pdf_path(tok) and _cert_pdf_path(tok).exists())
    hr_verified = bool((state or {}).get("hr_verified"))
    handover_confirmed = bool((state or {}).get("handover_confirmed")) or hr_verified or cert_exists
    return {
        "total_docs": total_docs,
        "signed_count": signed_count,
        "all_signed": total_docs > 0 and signed_count >= total_docs,
        "submitted": submitted,
        "submitted_at": str(docs.get("submitted_at") or ""),
        "handover_confirmed": handover_confirmed,
        "handover_confirmed_by": str((state or {}).get("handover_confirmed_by") or ""),
        "handover_confirmed_at": str((state or {}).get("handover_confirmed_at") or ""),
        "handover_notes": str((state or {}).get("handover_notes") or ""),
        "hr_verified": hr_verified,
        "hr_verified_by": str((state or {}).get("hr_verified_by") or ""),
        "hr_verified_at": str((state or {}).get("hr_verified_at") or ""),
        "certificate_generated": cert_exists,
        "certificate_info": cert_info,
        "certificate_sent": bool((state or {}).get("certificate_sent")),
        "certificate_sent_at": str((state or {}).get("certificate_sent_at") or ""),
    }


def refresh_offboarding_docs_with_details(
    docs_json: dict[str, Any], details: dict[str, str]
) -> dict[str, Any]:
    """Re-render all 4 offboarding document bodies with updated intern declaration details."""
    items = docs_json.get("items") if isinstance(docs_json.get("items"), dict) else {}
    merged = dict(docs_json.get("details") or {})
    merged.update({k: v for k, v in details.items() if v is not None})
    docs_json["details"] = merged
    for tmpl in OFFBOARDING_DOC_TEMPLATES:
        key = tmpl["key"]
        entry = dict(items.get(key) or {
            "key": key,
            "title": tmpl["title"],
            "short_title": tmpl["short_title"],
            "description": tmpl["description"],
        })
        entry["body"] = render_offboarding_doc_body(tmpl["default_body"], merged)
        items[key] = entry
    docs_json["items"] = items
    return docs_json


def create_or_get_offboarding_portal(
    *,
    candidate_id: str,
    request_id: str = "",
    profile: dict[str, Any],
    selected_keys: list[str] | None = None,
    edited_bodies: dict[str, str] | None = None,
) -> dict[str, Any]:
    existing = find_offboarding_portal(candidate_id=candidate_id, request_id=request_id)
    if existing and existing.get("portal_token") and selected_keys is None and not edited_bodies:
        if request_id and not existing.get("request_id"):
            existing["request_id"] = request_id
        docs = existing.get("documents_json") or {}
        refresh_offboarding_docs_with_details(
            docs,
            {
                "full_name": str(profile.get("full_name") or ""),
                "position": str(profile.get("position") or "Intern"),
                "joining_date": str(profile.get("joining_date") or ""),
                "last_working_day": str(profile.get("last_working_day") or ""),
                "phone": str(profile.get("phone") or ""),
                "paid_unpaid": "paid" if str(profile.get("internship_type") or "").strip().lower() == "paid" else "unpaid",
            },
        )
        existing["documents_json"] = docs
        existing["full_name"] = str(profile.get("full_name") or existing.get("full_name") or "")
        existing["email"] = str(profile.get("email") or existing.get("email") or "")
        save_offboarding_portal_state(str(existing["portal_token"]), existing)
        return existing

    token = str(existing["portal_token"]) if (existing and existing.get("portal_token")) else generate_offboarding_token()
    docs_json = build_offboarding_documents(profile)
    if selected_keys is not None:
        keep = set(selected_keys)
        docs_json["items"] = {k: v for k, v in docs_json["items"].items() if k in keep}
    if edited_bodies:
        for k, body in edited_bodies.items():
            if k in docs_json["items"] and (body or "").strip():
                docs_json["items"][k]["body"] = body.strip()
                docs_json["items"][k]["edited"] = True
    docs_json["portal_token"] = token
    docs_json["sent_at"] = datetime.now(timezone.utc).isoformat()
    state = {
        "portal_token": token,
        "candidate_id": candidate_id,
        "request_id": request_id or str((existing or {}).get("request_id") or ""),
        "full_name": str(profile.get("full_name") or ""),
        "email": str(profile.get("email") or ""),
        "documents_json": docs_json,
    }
    save_offboarding_portal_state(token, state)
    return state


def _offboarding_email_lines(
    *, full_name: str, portal_url: str, sender: str, note: str = ""
) -> list[str]:
    lines = [
        f"Hi {full_name},",
        "",
        "Your F13 Technologies offboarding formalities have been initiated.",
        "Please open your personal offboarding portal using the link below to review and digitally sign your exit documents:",
        "",
        portal_url,
        "",
        "Instructions:",
        "1. Open the portal link above (no login required).",
        "2. Fill in your declaration details (S/D/o, Address, Contact No., Date of Birth) and confirm the Exit Checklist.",
        "3. View and digitally sign the Offboarding PDF document.",
        "4. Click 'Submit Signed Offboarding Document to HR' once complete so we can proceed with your clearance and completion certificate.",
    ]
    if note:
        lines.extend(["", f"Note from HR: {note.strip()}"])
    lines.extend([
        "",
        f"If you have any questions, reply to {sender}.",
        "",
        "Best regards,",
        f"HR Team — F13 Technologies ({sender})",
    ])
    return lines


def send_offboarding_signing_email(
    *,
    to_email: str,
    full_name: str,
    portal_url: str,
    note: str = "",
) -> tuple[bool, str]:
    recipient = (to_email or "").strip()
    if not recipient or not settings.has_smtp:
        return False, "SMTP_PASS / GMAIL_APP_PASSWORD not set in .env"

    sender = settings.smtp_from or settings.smtp_user or settings.gmail_sender_email
    msg = EmailMessage()
    msg["Subject"] = "F13 Technologies — Complete & Sign Your Offboarding Documents"
    msg["From"] = sender
    msg["To"] = recipient
    msg.set_content("\n".join(_offboarding_email_lines(
        full_name=full_name,
        portal_url=portal_url,
        sender=sender,
        note=note,
    )))
    base_dir = Path(__file__).resolve().parent
    templates_dir = base_dir / "templates"
    if (templates_dir / "email_offboarding_signing.html").exists():
        env = Environment(
            loader=FileSystemLoader(str(templates_dir)),
            autoescape=select_autoescape(["html", "xml"]),
        )
        first_name = (full_name or "").strip().split()[0] if (full_name or "").strip() else "there"
        html_body = env.get_template("email_offboarding_signing.html").render(
            first_name=first_name,
            full_name=(full_name or "").strip(),
            portal_url=portal_url,
            note=(note or "").strip(),
        )
        msg.add_alternative(html_body, subtype="html")
        html_part = msg.get_payload()[1]
        logo_path = base_dir / "static" / "img" / "f13-logo.png"
        if logo_path.exists():
            html_part.add_related(
                logo_path.read_bytes(),
                maintype="image",
                subtype="png",
                cid="f13-brand-logo",
            )
    try:
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=15) as server:
                server.login(settings.smtp_user, settings.smtp_pass)
                server.send_message(msg)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as server:
                server.starttls()
                server.login(settings.smtp_user, settings.smtp_pass)
                server.send_message(msg)
        return True, ""
    except Exception as exc:
        return False, str(exc)


def build_offboarding_gmail_compose_url(
    *,
    to_email: str,
    full_name: str,
    portal_url: str,
    note: str = "",
    sender_email: str | None = None,
) -> str:
    sender = (sender_email or settings.gmail_sender_email).strip()
    subject = "F13 Technologies — Complete & Sign Your Offboarding Documents"
    body = "\n".join(_offboarding_email_lines(
        full_name=full_name,
        portal_url=portal_url,
        sender=sender,
        note=note,
    ))
    params = {
        "view": "cm",
        "fs": "1",
        "authuser": sender,
        "to": to_email,
        "su": subject,
        "body": body,
    }
    return f"https://mail.google.com/mail/?{urlencode(params, quote_via=quote)}"
