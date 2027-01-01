"""Self-service intern onboarding portal state, file storage, and validation helpers."""

from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_BASE_PORTAL_DIR = (
    Path(tempfile.gettempdir()) / "f13cms_onboarding_portal"
    if (os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"))
    else Path(__file__).resolve().parent / "onboarding_documents"
)

PORTAL_STATE_DIR = _BASE_PORTAL_DIR / ".portal_state"
PORTAL_UPLOAD_DIR = _BASE_PORTAL_DIR / "portal_uploads"

ALLOWED_PORTAL_UPLOAD_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
MAX_PORTAL_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB

REQUIRED_UPLOAD_TYPES = [
    "Aadhaar / UIDAI Card",
    "PAN Card",
    "Passport Size Photograph",
    "Updated Resume",
    "Educational Certificate / Marksheet",
    "College / Institution ID Card",
    "Address Proof",
    "Bank Details / Cancelled Cheque",
    "Other Supporting Document",
]
MANDATORY_UPLOAD_TYPES = [t for t in REQUIRED_UPLOAD_TYPES if t != "Other Supporting Document"]

REQUIRED_DETAIL_FIELDS = (
    ("full_name", "Full Name"),
    ("email", "Email ID"),
    ("phone", "Phone Number"),
    ("emergency_phone", "Emergency Phone Number"),
    ("address", "Address"),
)


def _ensure_dirs() -> bool:
    """Create portal storage directories if writable; return False on read-only FS."""
    try:
        PORTAL_STATE_DIR.mkdir(parents=True, exist_ok=True)
        PORTAL_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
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
    if not safe:
        return None
    if not _ensure_dirs():
        return None
    return PORTAL_STATE_DIR / f"{safe}.json"


def generate_portal_token() -> str:
    return secrets.token_urlsafe(24)


def sanitize_upload_filename(filename: str) -> tuple[str, str]:
    raw_name = Path(filename or "document.pdf").name
    ext = Path(raw_name).suffix.lower()
    stem = re.sub(r"[^a-zA-Z0-9._-]+", "-", Path(raw_name).stem).strip("-._") or "document"
    display_name = f"{stem}{ext}"
    stored_name = f"{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:8]}-{stem}{ext}"
    return stored_name, display_name


def _storage_client() -> Any:
    try:
        from config import settings
        if not settings.is_configured:
            return None
        from supabase import create_client
        key = settings.supabase_service_role_key or settings.supabase_key
        return create_client(settings.supabase_url, key)
    except Exception:
        return None


def save_portal_state(token: str, candidate: dict[str, Any], *, storage_client: Any = None) -> None:
    safe = _safe_token(token)
    if not safe:
        return
    docs_json = candidate.get("documents_json") if isinstance(candidate.get("documents_json"), dict) else {}
    record = {
        "id": str(candidate.get("id") or ""),
        "full_name": str(candidate.get("full_name") or ""),
        "email": str(candidate.get("email") or ""),
        "status": str(candidate.get("status") or "processing"),
        "doc_notes": str(candidate.get("doc_notes") or ""),
        "sent_doc_name": str(candidate.get("sent_doc_name") or ""),
        "sent_doc_url": str(candidate.get("sent_doc_url") or ""),
        "intern_info": str(candidate.get("intern_info") or ""),
        "added_by": str(candidate.get("added_by") or ""),
        "documents_json": docs_json,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        path = _state_path(safe)
        if path is not None:
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(record, indent=2), encoding="utf-8")
            tmp.replace(path)
    except OSError:
        pass
    try:
        from config import settings
        client = storage_client or _storage_client()
        if client is not None:
            client.storage.from_(settings.storage_bucket).upload(
                f"onboarding-portals/{safe}.json",
                json.dumps(record).encode("utf-8"),
                {"content-type": "application/json", "upsert": "true"},
            )
    except Exception:
        pass


def load_portal_state(token: str) -> dict[str, Any] | None:
    safe = _safe_token(token)
    if not safe:
        return None
    try:
        path = _state_path(safe)
        if path is not None and path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    try:
        from config import settings
        client = _storage_client()
        if client is not None:
            raw = client.storage.from_(settings.storage_bucket).download(f"onboarding-portals/{safe}.json")
            if raw:
                data = json.loads(raw.decode("utf-8"))
                if isinstance(data, dict):
                    try:
                        path = _state_path(safe)
                        if path is not None:
                            path.write_text(json.dumps(data, indent=2), encoding="utf-8")
                    except OSError:
                        pass
                    return data
    except Exception:
        pass
    return None


def delete_portal_state(token: str) -> None:
    path = _state_path(token)
    if path and path.exists():
        try:
            path.unlink()
        except OSError:
            pass


def save_portal_upload_file(filename: str, content: bytes) -> tuple[str, str]:
    _ensure_dirs()
    stored_name, display_name = sanitize_upload_filename(filename)
    dest = PORTAL_UPLOAD_DIR / stored_name
    dest.write_bytes(content)
    return stored_name, display_name


def get_portal_upload_path(stored_name: str) -> Path | None:
    safe = Path(stored_name or "").name
    if not safe or safe != stored_name:
        return None
    path = PORTAL_UPLOAD_DIR / safe
    if not path.exists() or not path.is_file():
        return None
    return path


def delete_portal_upload_file(stored_name: str) -> None:
    path = get_portal_upload_path(stored_name)
    if path is not None:
        try:
            path.unlink()
        except OSError:
            pass


def get_portal_progress(documents_json: dict[str, Any] | None) -> dict[str, Any]:
    dj = documents_json if isinstance(documents_json, dict) else {}
    items = dj.get("items") if isinstance(dj.get("items"), dict) else {}
    signatures = dj.get("signatures") if isinstance(dj.get("signatures"), dict) else {}
    uploaded_docs = dj.get("uploaded_docs") if isinstance(dj.get("uploaded_docs"), list) else []
    submission = dj.get("intern_submission") if isinstance(dj.get("intern_submission"), dict) else {}

    doc_keys = list(items.keys())
    signed_keys = [k for k in doc_keys if isinstance(signatures.get(k), dict) and str(signatures[k].get("signed_name") or "").strip()]
    total_docs = len(doc_keys)
    signed_count = len(signed_keys)
    all_signed = total_docs == 0 or signed_count >= total_docs
    uploaded_types = {str(f.get("doc_type") or "") for f in uploaded_docs if isinstance(f, dict)}
    required_uploads_total = len(MANDATORY_UPLOAD_TYPES)
    required_uploads_done = sum(1 for t in MANDATORY_UPLOAD_TYPES if t in uploaded_types)
    all_uploads_done = required_uploads_done >= required_uploads_total

    return {
        "total_docs": total_docs,
        "signed_count": signed_count,
        "signed_keys": signed_keys,
        "all_signed": all_signed,
        "uploaded_count": len(uploaded_docs),
        "required_uploads_done": required_uploads_done,
        "required_uploads_total": required_uploads_total,
        "all_uploads_done": all_uploads_done,
        "submitted": bool(submission.get("submitted_at")),
        "submitted_at": str(submission.get("submitted_at") or ""),
    }


def validate_submission_details(data: dict[str, Any]) -> tuple[dict[str, str], list[str]]:
    street = str(data.get("street") or "").strip()[:200]
    city = str(data.get("city") or "").strip()[:100]
    district = str(data.get("district") or "").strip()[:100]
    state_val = str(data.get("state") or "").strip()[:100]
    country = str(data.get("country") or "").strip()[:100]
    raw_address = str(data.get("address") or "").strip()[:600]
    combined_parts = [p for p in (street, city, district, state_val, country) if p]
    address = ", ".join(combined_parts) if combined_parts else raw_address

    clean = {
        "full_name": str(data.get("full_name") or "").strip()[:120],
        "email": str(data.get("email") or "").strip().lower()[:180],
        "phone": str(data.get("phone") or "").strip()[:40],
        "emergency_phone": str(data.get("emergency_phone") or "").strip()[:40],
        "emergency_name": str(data.get("emergency_name") or "").strip()[:120],
        "street": street,
        "city": city,
        "district": district,
        "state": state_val,
        "country": country,
        "address": address,
        "college": str(data.get("college") or "").strip()[:180],
        "dob": str(data.get("dob") or "").strip()[:40],
    }
    missing: list[str] = []
    for key, label in REQUIRED_DETAIL_FIELDS:
        if not clean[key]:
            missing.append(label)
    if clean["email"] and "@" not in clean["email"]:
        missing.append("Valid Email ID")
    return clean, missing


def format_intern_info_from_submission(details: dict[str, str], *, existing_info: str = "") -> str:
    """Build clean human-readable intern_info lines compatible with Active Interns modal."""
    lines: list[str] = []
    if details.get("phone"):
        lines.append(f"Phone: {details['phone']}")
    if details.get("emergency_phone"):
        em_label = f" ({details['emergency_name']})" if details.get("emergency_name") else ""
        lines.append(f"Emergency Phone: {details['emergency_phone']}{em_label}")
    if details.get("dob"):
        lines.append(f"Date of Birth: {details['dob']}")
    if details.get("college"):
        lines.append(f"College / Institution: {details['college']}")
    if details.get("address"):
        addr_flat = " ".join(details["address"].splitlines()).strip()
        lines.append(f"Address: {addr_flat}")

    if existing_info.strip():
        for raw_line in existing_info.splitlines():
            trimmed = raw_line.strip()
            if not trimmed:
                continue
            low = trimmed.lower()
            if not low.startswith(("phone:", "emergency phone:", "date of birth:", "college / institution:", "address:")):
                lines.append(trimmed)
    return "\n".join(lines)
