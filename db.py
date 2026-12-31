"""Supabase data access and authentication helpers for F13 CMS (optimized)."""

from __future__ import annotations

import hashlib
import mimetypes
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

from config import settings

try:
    from supabase import Client, ClientOptions, create_client
except ImportError:  # pragma: no cover - surfaced clearly at runtime
    Client = Any  # type: ignore[assignment,misc]
    ClientOptions = None  # type: ignore[assignment]
    create_client = None  # type: ignore[assignment]


VALID_STATUSES = {"draft", "published"}
VALID_ROLES = {"admin", "hr", "editor"}
DEFAULT_EDITOR_EMAILS = {"testing@example.com"}

PERMISSION_KEYS = (
    "can_add",
    "can_edit",
    "can_delete",
    "can_publish",
    "can_upload_media",
    "can_manage_categories",
    "can_manage_staff",
)

PERMISSION_LABELS = [
    ("can_add", "Data Add", "Create new pages, posts, and content blocks (as drafts unless Publish is enabled)."),
    ("can_edit", "Data Edit", "Modify existing pages, posts, and content blocks."),
    ("can_delete", "Data Remove", "Delete posts, pages, blocks, and media files."),
    ("can_publish", "Publish & Approve", "Publish content live and approve drafts from other staff."),
    ("can_upload_media", "Upload Media", "Upload images, videos, PDFs, or add external video URLs."),
    ("can_manage_categories", "Manage Categories", "Create, rename, or remove website sections/categories."),
    ("can_manage_staff", "Add & Manage Staff", "Create staff accounts, generate passwords, and set permissions."),
]

DEFAULT_ROLE_PERMISSIONS: dict[str, dict[str, bool]] = {
    "admin": {k: True for k in PERMISSION_KEYS},
    "hr": {
        "can_add": True,
        "can_edit": True,
        "can_delete": False,
        "can_publish": False,
        "can_upload_media": True,
        "can_manage_categories": False,
        "can_manage_staff": True,
    },
    "editor": {
        "can_add": True,
        "can_edit": True,
        "can_delete": False,
        "can_publish": False,
        "can_upload_media": True,
        "can_manage_categories": False,
        "can_manage_staff": False,
    },
}


def normalize_permissions(role: str, raw: dict[str, Any] | None = None) -> dict[str, bool]:
    """Build a complete boolean permissions dict for a role."""
    role_clean = (role or "editor").strip().lower()
    if role_clean == "admin":
        return {k: True for k in PERMISSION_KEYS}
    base = dict(DEFAULT_ROLE_PERMISSIONS.get(role_clean, DEFAULT_ROLE_PERMISSIONS["editor"]))
    if isinstance(raw, dict):
        for k in PERMISSION_KEYS:
            if k in raw:
                base[k] = bool(raw[k])
    if role_clean == "hr":
        base["can_manage_staff"] = True
    return base


VALID_BLOCK_TYPES = {
    "text",
    "heading",
    "image",
    "video",
    "card",
    "button",
    "contact_info",
}
VALID_MEDIA_TYPES = {"image", "video", "document", "other"}
VALID_SECTION_TYPES = {"company", "staff", "projects", "services", "contact", "general"}

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".m4v", ".ogv", ".ogg"}
ALLOWED_DOC_EXTENSIONS = {".pdf", ".txt", ".csv"}
ALLOWED_UPLOAD_EXTENSIONS = (
    ALLOWED_IMAGE_EXTENSIONS | ALLOWED_VIDEO_EXTENSIONS | ALLOWED_DOC_EXTENSIONS
)

ALLOWED_IMAGE_MIMES = {
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
    "image/svg+xml",
}
ALLOWED_VIDEO_MIMES = {
    "video/mp4",
    "video/webm",
    "video/quicktime",
    "video/x-m4v",
    "video/ogg",
    "application/ogg",
}
ALLOWED_DOC_MIMES = {
    "application/pdf",
    "text/plain",
    "text/csv",
}

DEFAULT_SECTION_ORDER = ["about", "staff", "projects", "services", "contact"]

SECTION_LABELS = {
    "company": {
        "title_label": "Title / Headline",
        "subtitle_label": "Tagline / Year / Label",
        "content_label": "Description / Story (Markdown)",
        "card_hint": "Add company mission, vision, milestones, office photos, or intro video.",
    },
    "staff": {
        "title_label": "Full Name",
        "subtitle_label": "Role / Designation",
        "content_label": "Short Bio (Markdown)",
        "card_hint": "Add team member profiles with name, role, bio, portrait image, and intro video.",
    },
    "projects": {
        "title_label": "Project Name",
        "subtitle_label": "Client / Tagline / Year",
        "content_label": "Project Overview (Markdown)",
        "card_hint": "Add portfolio projects with screenshots, demo videos, descriptions, and live links.",
    },
    "services": {
        "title_label": "Service Name",
        "subtitle_label": "Short Summary / Badge",
        "content_label": "Service Details (Markdown)",
        "card_hint": "Add services offered with visuals, explainer videos, and inquiry CTA links.",
    },
    "contact": {
        "title_label": "Label (e.g. Head Office, Sales)",
        "subtitle_label": "Primary Value (Phone / Email)",
        "content_label": "Address / Hours / Notes",
        "card_hint": "Add office addresses, phone numbers, emails, office photo, or location video.",
    },
    "general": {
        "title_label": "Title",
        "subtitle_label": "Subtitle / Label",
        "content_label": "Content (Markdown)",
        "card_hint": "Add any combination of text, headings, images, videos, cards, or links.",
    },
}


# ----------------------------------------------------------------------------
# Lightweight thread-safe caches for TLS connection reuse & category sidebar
# ----------------------------------------------------------------------------
_CACHE_LOCK = threading.Lock()
_CLIENT_CACHE: dict[str, tuple[float, Client]] = {}
_CLIENT_CACHE_TTL = 300.0  # 5 minutes
_CLIENT_CACHE_MAX = 32

_CATEGORIES_CACHE: tuple[float, list[dict[str, Any]]] | None = None
_CATEGORIES_CACHE_TTL = 60.0  # 1 minute (invalidated immediately on any write)

_ROLE_CACHE: dict[str, tuple[float, str, dict[str, bool]]] = {}
_ROLE_CACHE_TTL = 60.0


def invalidate_categories_cache() -> None:
    """Clear the cached categories list after any category mutation."""
    global _CATEGORIES_CACHE
    with _CACHE_LOCK:
        _CATEGORIES_CACHE = None


def invalidate_role_cache(email: str | None = None) -> None:
    """Clear cached user role(s) after any role assignment change."""
    with _CACHE_LOCK:
        if email:
            _ROLE_CACHE.pop(email.strip().lower(), None)
        else:
            _ROLE_CACHE.clear()


def _token_cache_key(token: str) -> str:
    return hashlib.sha256(f"{settings.supabase_url}:{token}".encode("utf-8")).hexdigest()


def _get_cached_client(cache_key: str) -> Client | None:
    now = time.monotonic()
    with _CACHE_LOCK:
        entry = _CLIENT_CACHE.get(cache_key)
        if entry and (now - entry[0]) < _CLIENT_CACHE_TTL:
            return entry[1]
        if entry:
            _CLIENT_CACHE.pop(cache_key, None)
    return None


def _set_cached_client(cache_key: str, client: Client) -> None:
    now = time.monotonic()
    with _CACHE_LOCK:
        if len(_CLIENT_CACHE) >= _CLIENT_CACHE_MAX:
            oldest_key = min(_CLIENT_CACHE.items(), key=lambda kv: kv[1][0])[0]
            _CLIENT_CACHE.pop(oldest_key, None)
        _CLIENT_CACHE[cache_key] = (now, client)


class CMSDatabaseError(Exception):
    """Raised when a Supabase request fails with a user-actionable message."""


class CMSSchemaUpgradeNeeded(CMSDatabaseError):
    """Raised when the dynamic CMS upgrade migration has not been run yet."""


class CMSAuthError(Exception):
    """Raised when Supabase authentication fails or the session is invalid."""


class CMSValidationError(Exception):
    """Raised when submitted form data fails validation."""


@dataclass
class AuthSession:
    """Authenticated user session tokens returned by Supabase Auth."""

    access_token: str
    refresh_token: str
    user_id: str
    email: str
    expires_at: int | None = None


def slugify(value: str, fallback: str = "item") -> str:
    """Convert arbitrary text into a URL-safe lowercase slug."""
    cleaned = value.strip().lower()
    cleaned = re.sub(r"[^a-z0-9\s-]", "", cleaned)
    cleaned = re.sub(r"[\s_-]+", "-", cleaned).strip("-")
    return cleaned or fallback


def sanitize_filename(filename: str) -> tuple[str, str]:
    """Return a safe storage object name and original display filename."""
    raw_name = Path(filename or "upload.png").name
    ext = Path(raw_name).suffix.lower()
    stem = re.sub(r"[^a-zA-Z0-9._-]+", "-", Path(raw_name).stem).strip("-._") or "file"
    display_name = f"{stem}{ext}"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    storage_name = f"{stamp}-{uuid.uuid4().hex[:8]}-{stem}{ext}"
    return storage_name, display_name


def detect_media_type(filename_or_url: str, content_type: str | None = None) -> str:
    """Infer 'image', 'video', 'document', or 'other' from MIME or extension."""
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("video/") or mime == "application/ogg":
        return "video"
    if mime in ALLOWED_DOC_MIMES:
        return "document"

    path = urlparse(filename_or_url or "").path
    ext = Path(path or filename_or_url or "").suffix.lower()
    if ext in ALLOWED_IMAGE_EXTENSIONS:
        return "image"
    if ext in ALLOWED_VIDEO_EXTENSIONS:
        return "video"
    if ext in ALLOWED_DOC_EXTENSIONS:
        return "document"

    lower = (filename_or_url or "").lower()
    if any(host in lower for host in ("youtube.com", "youtu.be", "vimeo.com", "loom.com")):
        return "video"
    return "other"


def extract_youtube_id(url: str | None) -> str | None:
    """Extract the YouTube video ID from common share/watch/embed URLs."""
    if not url:
        return None
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        return None
    host = (parsed.netloc or "").lower().removeprefix("www.")
    if host in {"youtube.com", "m.youtube.com"}:
        if parsed.path == "/watch":
            vid = parse_qs(parsed.query).get("v", [""])[0]
            return vid or None
        if parsed.path.startswith("/shorts/") or parsed.path.startswith("/embed/"):
            vid = parsed.path.split("/", 2)[2].split("/", 1)[0]
            return vid or None
    elif host == "youtu.be":
        vid = parsed.path.strip("/").split("/", 1)[0]
        return vid or None
    return None


def get_youtube_thumbnail(url: str | None) -> str | None:
    """Return a fast static thumbnail URL for YouTube links (lazy click-to-play)."""
    vid = extract_youtube_id(url)
    if not vid:
        return None
    return f"https://i.ytimg.com/vi/{quote(vid)}/hqdefault.jpg"


def get_video_embed_url(url: str | None) -> str | None:
    """Convert YouTube/Vimeo/Loom share URLs into safe embed URLs, else None."""
    if not url:
        return None
    raw = url.strip()
    yt_id = extract_youtube_id(raw)
    if yt_id:
        return f"https://www.youtube.com/embed/{quote(yt_id)}"
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        return None
    host = (parsed.netloc or "").lower().removeprefix("www.")
    if host == "vimeo.com":
        vid = parsed.path.strip("/").split("/", 1)[0]
        if vid.isdigit():
            return f"https://player.vimeo.com/video/{vid}"
    elif host == "player.vimeo.com" and parsed.path.startswith("/video/"):
        return raw
    elif host == "loom.com" and "/share/" in parsed.path:
        vid = parsed.path.split("/share/", 1)[1].split("/", 1)[0]
        if vid:
            return f"https://www.loom.com/embed/{quote(vid)}"
    return None


def is_valid_http_url(url: str | None) -> bool:
    if not url:
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def filter_blocks_list(
    blocks: list[dict[str, Any]],
    *,
    block_type: str = "",
    search: str = "",
) -> list[dict[str, Any]]:
    """Filter an already-fetched blocks list in memory without extra DB calls."""
    rows = blocks
    bt_clean = (block_type or "").strip().lower()
    if bt_clean in VALID_BLOCK_TYPES:
        if bt_clean == "text":
            rows = [
                b for b in rows if b.get("block_type") in {"text", "heading", "contact_info", "button"}
            ]
        else:
            rows = [b for b in rows if b.get("block_type") == bt_clean]
    q = (search or "").strip().lower()
    if q:
        rows = [
            b
            for b in rows
            if q in (b.get("title") or "").lower()
            or q in (b.get("subtitle") or "").lower()
            or q in (b.get("content") or "").lower()
            or q in (b.get("category") or "").lower()
        ]
    return rows


def filter_media_list(
    items: list[dict[str, Any]],
    *,
    media_type: str = "",
    category: str = "",
    search: str = "",
) -> list[dict[str, Any]]:
    """Filter an already-fetched media list in memory without extra DB calls."""
    rows = items
    mt_clean = (media_type or "").strip().lower()
    if mt_clean in VALID_MEDIA_TYPES:
        rows = [i for i in rows if (i.get("media_type") or "") == mt_clean]
    cat_clean = (category or "").strip()
    if cat_clean:
        rows = [i for i in rows if (i.get("category") or "") == cat_clean]
    q = (search or "").strip().lower()
    if q:
        rows = [
            i
            for i in rows
            if q in (i.get("file_name") or "").lower()
            or q in (i.get("caption") or "").lower()
            or q in (i.get("alt_text") or "").lower()
        ]
    return rows


def _is_missing_schema_error(exc: Exception) -> bool:
    code = str(getattr(exc, "code", "") or "")
    text = f"{getattr(exc, 'message', '')} {exc}".lower()
    return (
        code in {"42P01", "PGRST205", "42703", "PGRST204"}
        or "could not find the table" in text
        or "does not exist" in text
        or ("column" in text and "does not exist" in text)
        or ("could not find the" in text and "schema cache" in text)
    )


def _extract_error_message(exc: Exception) -> str:
    message = getattr(exc, "message", None)
    details = getattr(exc, "details", None)
    code = getattr(exc, "code", None)
    raw = str(exc)
    combined = f"{message or ''} {details or ''} {raw}".lower()

    if code == "23505" or "duplicate key" in combined:
        return "A record with that unique slug or name already exists."
    if code == "42501" and "row-level security" in combined:
        return (
            "Permission denied by Row Level Security (RLS). "
            "Sign in again or run the RLS policies in supabase/schema.sql."
        )
    if code == "42501" or "permission denied for table" in combined:
        return (
            "Database permission denied. Run the GRANT statements from "
            "supabase/migrations/20261229113000_dynamic_cms_upgrade.sql in Supabase SQL Editor."
        )
    if code in {"42P01", "PGRST205"} or "could not find the table" in combined:
        return (
            "Database table not found. Run "
            "supabase/migrations/20261229113000_dynamic_cms_upgrade.sql in your Supabase SQL Editor."
        )
    if "bucket not found" in combined:
        return (
            f"Storage bucket '{settings.storage_bucket}' was not found. "
            "Create a public bucket with that name in Supabase Storage or run supabase/schema.sql."
        )
    if message:
        parts = [str(message)]
        if details and str(details) != str(message):
            parts.append(str(details))
        return " — ".join(parts)
    return raw or "Unexpected Supabase error."


def _ensure_sdk_ready() -> None:
    if create_client is None:
        raise CMSDatabaseError(
            "The 'supabase' Python package is not installed. Run: pip install -r requirements.txt"
        )
    if not settings.is_configured:
        raise CMSDatabaseError(
            "Supabase is not configured. Copy .env.example to .env and set "
            "SUPABASE_URL and SUPABASE_KEY."
        )


def get_base_client() -> Client:
    """Return a cached anonymous Supabase client (reuses TLS keep-alive pool)."""
    _ensure_sdk_ready()
    key = _token_cache_key("__anon__")
    cached = _get_cached_client(key)
    if cached is not None:
        return cached
    client = create_client(settings.supabase_url, settings.supabase_key)
    _set_cached_client(key, client)
    return client


def get_authenticated_client(access_token: str) -> Client:
    """Return a cached Supabase client scoped to the signed-in admin's JWT.

    Reuses the persistent HTTP/TLS connection pool per token hash to eliminate
    repeated TLS handshakes on every dashboard click.
    """
    _ensure_sdk_ready()
    key = _token_cache_key(access_token)
    cached = _get_cached_client(key)
    if cached is not None:
        return cached

    if ClientOptions is not None:
        options = ClientOptions(
            headers={"Authorization": f"Bearer {access_token}"},
            persist_session=False,
            auto_refresh_token=False,
        )
        client = create_client(settings.supabase_url, settings.supabase_key, options=options)
    else:  # pragma: no cover
        client = create_client(settings.supabase_url, settings.supabase_key)
    try:
        client.postgrest.auth(access_token)
    except Exception:
        pass
    _set_cached_client(key, client)
    return client


def _session_from_response(response: Any) -> AuthSession:
    session = getattr(response, "session", None)
    user = getattr(response, "user", None) or (
        getattr(session, "user", None) if session else None
    )
    if not session or not getattr(session, "access_token", None):
        raise CMSAuthError("Invalid email or password.")
    return AuthSession(
        access_token=session.access_token,
        refresh_token=session.refresh_token or "",
        user_id=getattr(user, "id", "") or "",
        email=getattr(user, "email", "") or "",
        expires_at=getattr(session, "expires_at", None),
    )


def sign_in_admin(email: str, password: str) -> AuthSession:
    """Authenticate an admin user using Supabase Auth email/password."""
    email_clean = (email or "").strip().lower()
    if not email_clean or not password:
        raise CMSAuthError("Please enter both your email and password.")
    try:
        # Use a fresh auth client so login never mutates shared session state.
        _ensure_sdk_ready()
        client = create_client(settings.supabase_url, settings.supabase_key)
        response = client.auth.sign_in_with_password(
            {"email": email_clean, "password": password}
        )
        return _session_from_response(response)
    except (CMSDatabaseError, CMSAuthError):
        raise
    except Exception as exc:
        msg = _extract_error_message(exc)
        if "invalid login credentials" in msg.lower():
            raise CMSAuthError("Invalid email or password.") from exc
        if "email not confirmed" in msg.lower():
            raise CMSAuthError(
                "This user's email is not confirmed yet. Confirm it in Supabase Authentication -> Users."
            ) from exc
        raise CMSAuthError(f"Sign-in failed: {msg}") from exc


def refresh_admin_session(refresh_token: str) -> AuthSession:
    """Refresh an expired Supabase Auth session using its refresh token."""
    if not refresh_token:
        raise CMSAuthError("Session expired. Please sign in again.")
    try:
        _ensure_sdk_ready()
        client = create_client(settings.supabase_url, settings.supabase_key)
        response = client.auth.refresh_session(refresh_token)
        return _session_from_response(response)
    except Exception as exc:
        raise CMSAuthError("Session expired. Please sign in again.") from exc


def sign_out_admin(access_token: str) -> None:
    """Best-effort sign out and drop cached client for the token."""
    if not access_token:
        return
    with _CACHE_LOCK:
        _CLIENT_CACHE.pop(_token_cache_key(access_token), None)
    if not settings.is_configured or create_client is None:
        return
    try:
        client = get_authenticated_client(access_token)
        client.auth.sign_out()
    except Exception:
        pass
    finally:
        with _CACHE_LOCK:
            _CLIENT_CACHE.pop(_token_cache_key(access_token), None)


def _clone_category(cat: dict[str, Any]) -> dict[str, Any]:
    out = dict(cat)
    out.setdefault("description", "")
    out.setdefault("section_type", "general")
    out.setdefault("sort_order", 0)
    out["post_count"] = int(out.get("post_count") or 0)
    out["block_count"] = int(out.get("block_count") or 0)
    out["media_count"] = int(out.get("media_count") or 0)
    return out


class CMSRepository:
    """Optimized repository encapsulating all F13 CMS CRUD operations."""

    def __init__(self, client: Client, bucket: str | None = None) -> None:
        self.client = client
        self.bucket = bucket or settings.storage_bucket

    def _sort_categories(self, categories: list[dict[str, Any]]) -> list[dict[str, Any]]:
        def _key(cat: dict[str, Any]) -> tuple[int, str]:
            order = cat.get("sort_order")
            if order is None or order == 0:
                slug = cat.get("slug") or ""
                if slug in DEFAULT_SECTION_ORDER:
                    return (DEFAULT_SECTION_ORDER.index(slug) + 1, (cat.get("name") or "").lower())
                return (999, (cat.get("name") or "").lower())
            return (int(order), (cat.get("name") or "").lower())

        return sorted(categories, key=_key)

    def _fetch_categories_raw(self, use_cache: bool = True) -> list[dict[str, Any]]:
        global _CATEGORIES_CACHE
        if use_cache:
            now = time.monotonic()
            with _CACHE_LOCK:
                if _CATEGORIES_CACHE and (now - _CATEGORIES_CACHE[0]) < _CATEGORIES_CACHE_TTL:
                    return [_clone_category(c) for c in _CATEGORIES_CACHE[1]]

        try:
            resp = self.client.table("categories").select("*").execute()
            rows = self._sort_categories([_clone_category(c) for c in (resp.data or [])])
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        if use_cache:
            with _CACHE_LOCK:
                _CATEGORIES_CACHE = (time.monotonic(), [_clone_category(c) for c in rows])
        return rows

    def _attach_counts(
        self,
        categories: list[dict[str, Any]],
        *,
        posts: list[dict[str, Any]] | None = None,
        blocks: list[dict[str, Any]] | None = None,
        media: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        by_slug = {c["slug"]: c for c in categories if c.get("slug")}
        for c in categories:
            c["post_count"] = 0
            c["block_count"] = 0
            c["media_count"] = 0
        for row in posts or []:
            target = by_slug.get(row.get("category") or "")
            if target is not None:
                target["post_count"] += 1
        for row in blocks or []:
            target = by_slug.get(row.get("category") or "")
            if target is not None:
                target["block_count"] += 1
        for row in media or []:
            target = by_slug.get(row.get("category") or "")
            if target is not None:
                target["media_count"] += 1
        return categories

    def list_categories(
        self,
        include_counts: bool = False,
        *,
        use_cache: bool = True,
    ) -> list[dict[str, Any]]:
        """List all categories ordered cleanly, fetching counts in parallel when requested."""
        if not include_counts:
            return self._fetch_categories_raw(use_cache=use_cache)

        def _q_posts() -> list[dict[str, Any]]:
            try:
                return self.client.table("posts").select("category").execute().data or []
            except Exception:
                return []

        def _q_blocks() -> list[dict[str, Any]]:
            try:
                return self.client.table("content_blocks").select("category").execute().data or []
            except Exception:
                return []

        def _q_media() -> list[dict[str, Any]]:
            try:
                return self.client.table("media").select("category").execute().data or []
            except Exception:
                return []

        with ThreadPoolExecutor(max_workers=4) as pool:
            f_cats = pool.submit(self._fetch_categories_raw, use_cache)
            f_posts = pool.submit(_q_posts)
            f_blocks = pool.submit(_q_blocks)
            f_media = pool.submit(_q_media)
            categories = f_cats.result()
            return self._attach_counts(
                categories,
                posts=f_posts.result(),
                blocks=f_blocks.result(),
                media=f_media.result(),
            )

    def get_category_by_slug(self, slug: str) -> dict[str, Any] | None:
        categories = self._fetch_categories_raw(use_cache=True)
        return next((c for c in categories if c.get("slug") == slug), None)

    def create_category(
        self,
        name: str,
        slug: str = "",
        description: str = "",
        section_type: str = "general",
        sort_order: int = 0,
    ) -> dict[str, Any]:
        name_clean = (name or "").strip()
        if not name_clean:
            raise CMSValidationError("Category name is required.")
        slug_clean = slugify(slug or name_clean, fallback="category")
        sec_clean = (section_type or "general").strip().lower()
        if sec_clean not in VALID_SECTION_TYPES:
            sec_clean = "general"

        payload: dict[str, Any] = {
            "name": name_clean,
            "slug": slug_clean,
            "description": (description or "").strip(),
            "section_type": sec_clean,
            "sort_order": int(sort_order or 0),
        }
        try:
            resp = self.client.table("categories").insert(payload).execute()
        except Exception as exc:
            if _is_missing_schema_error(exc):
                try:
                    resp = (
                        self.client.table("categories")
                        .insert({"name": name_clean, "slug": slug_clean})
                        .execute()
                    )
                except Exception as inner:
                    raise CMSDatabaseError(_extract_error_message(inner)) from inner
            else:
                raise CMSDatabaseError(_extract_error_message(exc)) from exc
        invalidate_categories_cache()
        rows = resp.data or []
        return rows[0] if rows else payload

    def update_category(
        self,
        category_id: str,
        name: str,
        slug: str = "",
        description: str = "",
        section_type: str = "general",
        sort_order: int = 0,
    ) -> dict[str, Any]:
        name_clean = (name or "").strip()
        if not name_clean:
            raise CMSValidationError("Category name is required.")
        slug_clean = slugify(slug or name_clean, fallback="category")
        sec_clean = (section_type or "general").strip().lower()
        if sec_clean not in VALID_SECTION_TYPES:
            sec_clean = "general"

        payload: dict[str, Any] = {
            "name": name_clean,
            "slug": slug_clean,
            "description": (description or "").strip(),
            "section_type": sec_clean,
            "sort_order": int(sort_order or 0),
        }
        try:
            resp = (
                self.client.table("categories")
                .update(payload)
                .eq("id", category_id)
                .execute()
            )
        except Exception as exc:
            if _is_missing_schema_error(exc):
                try:
                    resp = (
                        self.client.table("categories")
                        .update({"name": name_clean, "slug": slug_clean})
                        .eq("id", category_id)
                        .execute()
                    )
                except Exception as inner:
                    raise CMSDatabaseError(_extract_error_message(inner)) from inner
            else:
                raise CMSDatabaseError(_extract_error_message(exc)) from exc
        invalidate_categories_cache()
        rows = resp.data or []
        return rows[0] if rows else {"id": category_id, **payload}

    def delete_category(self, category_id: str) -> None:
        try:
            self.client.table("categories").delete().eq("id", category_id).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        invalidate_categories_cache()

    # ------------------------------------------------------------------
    # Overview / Metrics (single parallel wave — zero duplicate queries!)
    # ------------------------------------------------------------------
    def get_overview(self, recent_limit: int = 6) -> dict[str, Any]:
        """Fetch overview KPIs, sections, recent pages, posts, and media in ONE parallel wave."""
        schema_upgrade_needed = False

        def _q_posts() -> list[dict[str, Any]]:
            return (
                self.client.table("posts")
                .select("id,title,slug,author,status,category,featured_image_url,updated_at")
                .order("updated_at", desc=True)
                .execute()
            ).data or []

        def _q_media() -> list[dict[str, Any]]:
            rows = (
                self.client.table("media")
                .select("id,file_name,file_url,media_type,category,uploaded_at")
                .order("uploaded_at", desc=True)
                .execute()
            ).data or []
            for item in rows:
                item.setdefault(
                    "media_type",
                    detect_media_type(item.get("file_url") or item.get("file_name") or ""),
                )
            return rows

        def _q_pages() -> tuple[list[dict[str, Any]], bool]:
            try:
                rows = (
                    self.client.table("pages")
                    .select("id,title,slug,category,status,updated_at")
                    .order("updated_at", desc=True)
                    .execute()
                ).data or []
                return rows, False
            except Exception as exc:
                if _is_missing_schema_error(exc):
                    return [], True
                raise

        def _q_blocks() -> tuple[list[dict[str, Any]], bool]:
            try:
                rows = (
                    self.client.table("content_blocks")
                    .select("id,category,block_type")
                    .execute()
                ).data or []
                return rows, False
            except Exception as exc:
                if _is_missing_schema_error(exc):
                    return [], True
                raise

        try:
            with ThreadPoolExecutor(max_workers=5) as pool:
                f_cats = pool.submit(self._fetch_categories_raw, True)
                f_posts = pool.submit(_q_posts)
                f_media = pool.submit(_q_media)
                f_pages = pool.submit(_q_pages)
                f_blocks = pool.submit(_q_blocks)

                categories = f_cats.result()
                posts = f_posts.result()
                media = f_media.result()
                pages, pages_missing = f_pages.result()
                blocks, blocks_missing = f_blocks.result()
                schema_upgrade_needed = pages_missing or blocks_missing
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        categories = self._attach_counts(categories, posts=posts, blocks=blocks, media=media)

        images_count = sum(1 for m in media if m.get("media_type") == "image")
        videos_count = sum(1 for m in media if m.get("media_type") == "video")
        video_blocks_count = sum(1 for b in blocks if b.get("block_type") == "video")
        text_blocks_count = sum(
            1
            for b in blocks
            if b.get("block_type") in {"text", "heading", "contact_info", "card", "button"}
        )

        total_posts = len(posts)
        published_posts = sum(1 for p in posts if p.get("status") == "published")
        draft_posts = sum(1 for p in posts if p.get("status") == "draft")
        published_pages = sum(1 for p in pages if p.get("status") == "published")

        return {
            "schema_upgrade_needed": schema_upgrade_needed,
            "metrics": {
                "total_pages": len(pages),
                "published_pages": published_pages,
                "total_blocks": len(blocks),
                "text_blocks": text_blocks_count,
                "images_count": images_count,
                "videos_count": videos_count + video_blocks_count,
                "total_categories": len(categories),
                "total_posts": total_posts,
                "published_posts": published_posts,
                "draft_posts": draft_posts,
                "published_ratio": (
                    round((published_posts / total_posts) * 100) if total_posts else 0
                ),
            },
            "categories": categories,
            "recent_pages": pages[:recent_limit],
            "recent_posts": posts[:recent_limit],
            "recent_media": media[:6],
            "categories_map": {c["slug"]: c["name"] for c in categories if c.get("slug")},
        }

    # ------------------------------------------------------------------
    # Dynamic Pages CRUD
    # ------------------------------------------------------------------
    def list_pages(
        self,
        *,
        search: str = "",
        status: str = "",
        category: str = "",
        include_block_counts: bool = True,
    ) -> list[dict[str, Any]]:
        try:
            query = (
                self.client.table("pages")
                .select("id,title,slug,description,category,status,sort_order,created_at,updated_at")
                .order("sort_order")
                .order("updated_at", desc=True)
            )
            status_clean = (status or "").strip().lower()
            if status_clean in VALID_STATUSES:
                query = query.eq("status", status_clean)
            cat_clean = (category or "").strip()
            if cat_clean:
                query = query.eq("category", cat_clean)

            if include_block_counts:
                def _q_counts() -> list[dict[str, Any]]:
                    try:
                        return self.client.table("content_blocks").select("page_id").execute().data or []
                    except Exception:
                        return []

                with ThreadPoolExecutor(max_workers=2) as pool:
                    f_pages = pool.submit(lambda: query.execute().data or [])
                    f_counts = pool.submit(_q_counts)
                    pages = f_pages.result()
                    counts_rows = f_counts.result()
                counts: dict[str, int] = {}
                for row in counts_rows:
                    pid = row.get("page_id")
                    if pid:
                        counts[pid] = counts.get(pid, 0) + 1
                for p in pages:
                    p["block_count"] = counts.get(p.get("id", ""), 0)
            else:
                pages = query.execute().data or []
        except Exception as exc:
            if _is_missing_schema_error(exc):
                raise CMSSchemaUpgradeNeeded(
                    "Dynamic pages table not found. Run supabase/migrations/20261229113000_dynamic_cms_upgrade.sql in Supabase SQL Editor."
                ) from exc
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        q = (search or "").strip().lower()
        if q:
            pages = [
                p
                for p in pages
                if q in (p.get("title") or "").lower()
                or q in (p.get("slug") or "").lower()
                or q in (p.get("description") or "").lower()
            ]
        return pages

    def get_page(self, page_id: str) -> dict[str, Any] | None:
        try:
            resp = (
                self.client.table("pages")
                .select("*")
                .eq("id", page_id)
                .limit(1)
                .execute()
            )
        except Exception as exc:
            if _is_missing_schema_error(exc):
                raise CMSSchemaUpgradeNeeded(
                    "Run supabase/migrations/20261229113000_dynamic_cms_upgrade.sql in Supabase SQL Editor."
                ) from exc
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        return rows[0] if rows else None

    def get_page_by_slug(self, slug: str) -> dict[str, Any] | None:
        try:
            resp = (
                self.client.table("pages")
                .select("*")
                .eq("slug", slug)
                .limit(1)
                .execute()
            )
        except Exception as exc:
            if _is_missing_schema_error(exc):
                raise CMSSchemaUpgradeNeeded(
                    "Run supabase/migrations/20261229113000_dynamic_cms_upgrade.sql in Supabase SQL Editor."
                ) from exc
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        return rows[0] if rows else None

    def create_page(
        self,
        *,
        title: str,
        slug: str = "",
        description: str = "",
        category: str = "",
        status: str = "draft",
        seo_title: str = "",
        seo_description: str = "",
        sort_order: int = 0,
    ) -> dict[str, Any]:
        title_clean = (title or "").strip()
        if not title_clean:
            raise CMSValidationError("Page title is required.")
        status_clean = (status or "draft").strip().lower()
        if status_clean not in VALID_STATUSES:
            raise CMSValidationError("Status must be 'draft' or 'published'.")
        payload = {
            "title": title_clean,
            "slug": slugify(slug or title_clean, fallback="page"),
            "description": (description or "").strip(),
            "category": (category or "").strip() or None,
            "status": status_clean,
            "seo_title": (seo_title or "").strip(),
            "seo_description": (seo_description or "").strip(),
            "sort_order": int(sort_order or 0),
        }
        try:
            resp = self.client.table("pages").insert(payload).execute()
        except Exception as exc:
            if _is_missing_schema_error(exc):
                raise CMSSchemaUpgradeNeeded(
                    "Run supabase/migrations/20261229113000_dynamic_cms_upgrade.sql in Supabase SQL Editor."
                ) from exc
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        return rows[0] if rows else payload

    def update_page(
        self,
        page_id: str,
        *,
        title: str,
        slug: str = "",
        description: str = "",
        category: str = "",
        status: str = "draft",
        seo_title: str = "",
        seo_description: str = "",
        sort_order: int = 0,
    ) -> dict[str, Any]:
        title_clean = (title or "").strip()
        if not title_clean:
            raise CMSValidationError("Page title is required.")
        status_clean = (status or "draft").strip().lower()
        if status_clean not in VALID_STATUSES:
            raise CMSValidationError("Status must be 'draft' or 'published'.")
        payload = {
            "title": title_clean,
            "slug": slugify(slug or title_clean, fallback="page"),
            "description": (description or "").strip(),
            "category": (category or "").strip() or None,
            "status": status_clean,
            "seo_title": (seo_title or "").strip(),
            "seo_description": (seo_description or "").strip(),
            "sort_order": int(sort_order or 0),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            resp = self.client.table("pages").update(payload).eq("id", page_id).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        return rows[0] if rows else {"id": page_id, **payload}

    def delete_page(self, page_id: str) -> None:
        try:
            self.client.table("pages").delete().eq("id", page_id).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    # ------------------------------------------------------------------
    # Content Blocks CRUD
    # ------------------------------------------------------------------
    def list_blocks(
        self,
        *,
        page_id: str | None = None,
        category: str | None = None,
        block_type: str = "",
        block_types: list[str] | None = None,
        status: str = "",
        search: str = "",
    ) -> list[dict[str, Any]]:
        try:
            query = (
                self.client.table("content_blocks")
                .select("*")
                .order("sort_order")
                .order("created_at")
            )
            if page_id:
                query = query.eq("page_id", page_id)
            if category:
                query = query.eq("category", category)
            bt_clean = (block_type or "").strip().lower()
            if bt_clean in VALID_BLOCK_TYPES:
                query = query.eq("block_type", bt_clean)
            elif block_types:
                query = query.in_("block_type", block_types)
            st_clean = (status or "").strip().lower()
            if st_clean in VALID_STATUSES:
                query = query.eq("status", st_clean)
            resp = query.execute()
        except Exception as exc:
            if _is_missing_schema_error(exc):
                raise CMSSchemaUpgradeNeeded(
                    "Content blocks table not found. Run supabase/migrations/20261229113000_dynamic_cms_upgrade.sql in Supabase SQL Editor."
                ) from exc
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        return filter_blocks_list(resp.data or [], search=search)

    def get_block(self, block_id: str) -> dict[str, Any] | None:
        try:
            resp = (
                self.client.table("content_blocks")
                .select("*")
                .eq("id", block_id)
                .limit(1)
                .execute()
            )
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        return rows[0] if rows else None

    def _next_sort_order(
        self,
        *,
        page_id: str | None = None,
        category: str | None = None,
    ) -> int:
        try:
            query = (
                self.client.table("content_blocks")
                .select("sort_order")
                .order("sort_order", desc=True)
                .limit(1)
            )
            if page_id:
                query = query.eq("page_id", page_id)
            elif category:
                query = query.eq("category", category)
            rows = query.execute().data or []
            if not rows:
                return 1
            return int(rows[0].get("sort_order") or 0) + 1
        except Exception:
            return 1

    def _validate_block_payload(
        self,
        *,
        page_id: str | None,
        category: str | None,
        block_type: str,
        title: str,
        subtitle: str,
        content: str,
        media_url: str,
        thumbnail_url: str,
        metadata: dict[str, Any] | None,
        status: str,
        sort_order: int | None,
    ) -> dict[str, Any]:
        bt_clean = (block_type or "text").strip().lower()
        if bt_clean not in VALID_BLOCK_TYPES:
            raise CMSValidationError(f"Invalid block type: {bt_clean}.")

        status_clean = (status or "published").strip().lower()
        if status_clean not in VALID_STATUSES:
            raise CMSValidationError("Status must be 'draft' or 'published'.")

        media_clean = (media_url or "").strip() or None
        if media_clean and not is_valid_http_url(media_clean):
            raise CMSValidationError("Media URL must start with http:// or https://.")

        thumb_clean = (thumbnail_url or "").strip() or None
        if thumb_clean and not is_valid_http_url(thumb_clean):
            raise CMSValidationError("Thumbnail URL must start with http:// or https://.")

        if bt_clean in {"image", "video"} and not media_clean:
            raise CMSValidationError(
                f"Please upload or select a {bt_clean} URL for this {bt_clean} block."
            )

        clean_meta = {
            str(k): str(v).strip()
            for k, v in (metadata or {}).items()
            if str(v or "").strip()
        }

        payload: dict[str, Any] = {
            "page_id": (page_id or "").strip() or None,
            "category": (category or "").strip() or None,
            "block_type": bt_clean,
            "title": (title or "").strip(),
            "subtitle": (subtitle or "").strip(),
            "content": content or "",
            "media_url": media_clean,
            "thumbnail_url": thumb_clean,
            "metadata": clean_meta,
            "status": status_clean,
        }
        if sort_order is not None:
            payload["sort_order"] = int(sort_order)
        return payload

    def create_block(
        self,
        *,
        page_id: str | None = None,
        category: str | None = None,
        block_type: str = "text",
        title: str = "",
        subtitle: str = "",
        content: str = "",
        media_url: str = "",
        thumbnail_url: str = "",
        metadata: dict[str, Any] | None = None,
        status: str = "published",
        sort_order: int | None = None,
    ) -> dict[str, Any]:
        payload = self._validate_block_payload(
            page_id=page_id,
            category=category,
            block_type=block_type,
            title=title,
            subtitle=subtitle,
            content=content,
            media_url=media_url,
            thumbnail_url=thumbnail_url,
            metadata=metadata,
            status=status,
            sort_order=(
                sort_order
                if sort_order is not None
                else self._next_sort_order(page_id=page_id, category=category)
            ),
        )
        try:
            resp = self.client.table("content_blocks").insert(payload).execute()
        except Exception as exc:
            if _is_missing_schema_error(exc):
                raise CMSSchemaUpgradeNeeded(
                    "Run supabase/migrations/20261229113000_dynamic_cms_upgrade.sql in Supabase SQL Editor."
                ) from exc
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        return rows[0] if rows else payload

    def update_block(
        self,
        block_id: str,
        *,
        page_id: str | None = None,
        category: str | None = None,
        block_type: str = "text",
        title: str = "",
        subtitle: str = "",
        content: str = "",
        media_url: str = "",
        thumbnail_url: str = "",
        metadata: dict[str, Any] | None = None,
        status: str = "published",
        sort_order: int | None = None,
    ) -> dict[str, Any]:
        payload = self._validate_block_payload(
            page_id=page_id,
            category=category,
            block_type=block_type,
            title=title,
            subtitle=subtitle,
            content=content,
            media_url=media_url,
            thumbnail_url=thumbnail_url,
            metadata=metadata,
            status=status,
            sort_order=sort_order,
        )
        payload["updated_at"] = datetime.now(timezone.utc).isoformat()
        try:
            resp = (
                self.client.table("content_blocks")
                .update(payload)
                .eq("id", block_id)
                .execute()
            )
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        return rows[0] if rows else {"id": block_id, **payload}

    def toggle_block_status(self, block_id: str) -> dict[str, Any] | None:
        try:
            rows = (
                self.client.table("content_blocks")
                .select("id,status")
                .eq("id", block_id)
                .limit(1)
                .execute()
            ).data or []
            if not rows:
                return None
            next_status = "draft" if rows[0].get("status") == "published" else "published"
            resp = (
                self.client.table("content_blocks")
                .update(
                    {
                        "status": next_status,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
                .eq("id", block_id)
                .execute()
            )
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        return (resp.data or [{"id": block_id, "status": next_status}])[0]

    def move_block(
        self,
        block_id: str,
        direction: str,
        *,
        scope_page_id: str | None = None,
        scope_category: str | None = None,
    ) -> None:
        query = (
            self.client.table("content_blocks")
            .select("id,sort_order,created_at")
            .order("sort_order")
            .order("created_at")
        )
        if scope_page_id:
            query = query.eq("page_id", scope_page_id)
        elif scope_category:
            query = query.eq("category", scope_category)
        siblings = query.execute().data or []

        idx = next((i for i, b in enumerate(siblings) if b.get("id") == block_id), -1)
        if idx == -1:
            return
        swap_idx = idx - 1 if direction == "up" else idx + 1
        if swap_idx < 0 or swap_idx >= len(siblings):
            return

        for pos, item in enumerate(siblings, start=1):
            item["_new_order"] = pos
        siblings[idx]["_new_order"], siblings[swap_idx]["_new_order"] = (
            siblings[swap_idx]["_new_order"],
            siblings[idx]["_new_order"],
        )

        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                futs = [
                    pool.submit(
                        lambda it: self.client.table("content_blocks")
                        .update({"sort_order": it["_new_order"]})
                        .eq("id", it["id"])
                        .execute(),
                        item,
                    )
                    for item in (siblings[idx], siblings[swap_idx])
                ]
                for fut in futs:
                    fut.result()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def delete_block(self, block_id: str) -> None:
        try:
            self.client.table("content_blocks").delete().eq("id", block_id).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    # ------------------------------------------------------------------
    # Posts CRUD (selective columns on list view)
    # ------------------------------------------------------------------
    def list_posts(
        self,
        search: str = "",
        status: str = "",
        category: str = "",
        *,
        include_content: bool = False,
    ) -> list[dict[str, Any]]:
        columns = (
            "*"
            if include_content
            else "id,title,slug,author,status,category,featured_image_url,created_at,updated_at"
        )
        try:
            query = self.client.table("posts").select(columns).order("updated_at", desc=True)
            status_clean = (status or "").strip().lower()
            if status_clean in VALID_STATUSES:
                query = query.eq("status", status_clean)
            category_clean = (category or "").strip()
            if category_clean:
                query = query.eq("category", category_clean)
            resp = query.execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        posts = resp.data or []
        search_clean = (search or "").strip().lower()
        if search_clean:
            posts = [
                p
                for p in posts
                if search_clean in (p.get("title") or "").lower()
                or search_clean in (p.get("slug") or "").lower()
                or search_clean in (p.get("author") or "").lower()
                or search_clean in (p.get("category") or "").lower()
            ]
        return posts

    def get_post(self, post_id: str) -> dict[str, Any] | None:
        try:
            resp = (
                self.client.table("posts")
                .select("*")
                .eq("id", post_id)
                .limit(1)
                .execute()
            )
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        return rows[0] if rows else None

    def _validate_post_payload(
        self,
        *,
        title: str,
        slug: str,
        content: str,
        author: str,
        status: str,
        category: str,
        featured_image_url: str,
    ) -> dict[str, Any]:
        title_clean = (title or "").strip()
        if not title_clean:
            raise CMSValidationError("Post title is required.")

        slug_clean = slugify(slug or title_clean, fallback="post")
        status_clean = (status or "draft").strip().lower()
        if status_clean not in VALID_STATUSES:
            raise CMSValidationError("Status must be either 'draft' or 'published'.")

        author_clean = (author or "").strip() or "Admin"
        category_clean = (category or "").strip() or None
        image_url_clean = (featured_image_url or "").strip() or None
        if image_url_clean and not is_valid_http_url(image_url_clean):
            raise CMSValidationError(
                "Featured image URL must start with http:// or https://."
            )

        return {
            "title": title_clean,
            "slug": slug_clean,
            "content": content or "",
            "author": author_clean,
            "status": status_clean,
            "category": category_clean,
            "featured_image_url": image_url_clean,
        }

    def create_post(
        self,
        *,
        title: str,
        slug: str,
        content: str,
        author: str,
        status: str,
        category: str,
        featured_image_url: str,
    ) -> dict[str, Any]:
        payload = self._validate_post_payload(
            title=title,
            slug=slug,
            content=content,
            author=author,
            status=status,
            category=category,
            featured_image_url=featured_image_url,
        )
        try:
            resp = self.client.table("posts").insert(payload).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        return rows[0] if rows else payload

    def update_post(
        self,
        post_id: str,
        *,
        title: str,
        slug: str,
        content: str,
        author: str,
        status: str,
        category: str,
        featured_image_url: str,
    ) -> dict[str, Any]:
        payload = self._validate_post_payload(
            title=title,
            slug=slug,
            content=content,
            author=author,
            status=status,
            category=category,
            featured_image_url=featured_image_url,
        )
        payload["updated_at"] = datetime.now(timezone.utc).isoformat()
        try:
            resp = self.client.table("posts").update(payload).eq("id", post_id).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        return rows[0] if rows else payload

    def delete_post(self, post_id: str) -> None:
        try:
            self.client.table("posts").delete().eq("id", post_id).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    # ------------------------------------------------------------------
    # Media Library
    # ------------------------------------------------------------------
    def list_media(
        self,
        *,
        media_type: str = "",
        category: str = "",
        search: str = "",
    ) -> list[dict[str, Any]]:
        try:
            resp = (
                self.client.table("media")
                .select("*")
                .order("uploaded_at", desc=True)
                .execute()
            )
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        items = resp.data or []
        for item in items:
            inferred = detect_media_type(
                item.get("file_url") or item.get("file_name") or "",
                item.get("mime_type"),
            )
            item.setdefault("media_type", inferred)
            item.setdefault("category", None)
            item.setdefault("alt_text", "")
            item.setdefault("caption", "")
            item.setdefault("is_external", False)

        return filter_media_list(
            items, media_type=media_type, category=category, search=search
        )

    def upload_media(
        self,
        *,
        filename: str,
        content: bytes,
        content_type: str | None = None,
        category: str = "",
        alt_text: str = "",
        caption: str = "",
    ) -> dict[str, Any]:
        if not content:
            raise CMSValidationError("The selected file is empty.")
        if len(content) > settings.max_upload_bytes:
            limit_mb = settings.max_upload_bytes // (1024 * 1024)
            raise CMSValidationError(
                f"File exceeds the {limit_mb} MB upload limit. For larger videos, use 'Add Video / Media URL'."
            )

        ext = Path(filename or "").suffix.lower()
        if ext not in ALLOWED_UPLOAD_EXTENSIONS:
            allowed = ", ".join(sorted(e.lstrip(".") for e in ALLOWED_UPLOAD_EXTENSIONS))
            raise CMSValidationError(f"Unsupported file type. Allowed: {allowed}.")

        guessed_mime = (
            content_type
            or mimetypes.guess_type(filename)[0]
            or "application/octet-stream"
        ).split(";", 1)[0].strip().lower()
        if guessed_mime == "application/octet-stream":
            guessed_mime = (
                mimetypes.guess_type(f"file{ext}")[0] or "application/octet-stream"
            )

        allowed_mimes = ALLOWED_IMAGE_MIMES | ALLOWED_VIDEO_MIMES | ALLOWED_DOC_MIMES
        if guessed_mime not in allowed_mimes:
            raise CMSValidationError("Only valid image, video (MP4/WebM/MOV), or PDF files are allowed.")

        media_type = detect_media_type(filename, guessed_mime)
        storage_name, display_name = sanitize_filename(filename)

        try:
            storage = self.client.storage.from_(self.bucket)
            storage.upload(
                path=storage_name,
                file=content,
                file_options={"content-type": guessed_mime, "upsert": "false"},
            )
            public_url_resp = storage.get_public_url(storage_name)
            if isinstance(public_url_resp, dict):
                public_url = (
                    public_url_resp.get("publicUrl")
                    or public_url_resp.get("public_url")
                    or ""
                )
            else:
                public_url = str(public_url_resp or "")
            if not public_url:
                public_url = (
                    f"{settings.supabase_url}/storage/v1/object/public/"
                    f"{quote(self.bucket)}/{quote(storage_name)}"
                )

            payload: dict[str, Any] = {
                "file_name": display_name,
                "file_url": public_url,
                "media_type": media_type,
                "category": (category or "").strip() or None,
                "mime_type": guessed_mime,
                "alt_text": (alt_text or "").strip(),
                "caption": (caption or "").strip(),
                "is_external": False,
            }
            try:
                resp = self.client.table("media").insert(payload).execute()
            except Exception as insert_exc:
                if _is_missing_schema_error(insert_exc):
                    resp = (
                        self.client.table("media")
                        .insert({"file_name": display_name, "file_url": public_url})
                        .execute()
                    )
                else:
                    raise
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        rows = resp.data or []
        return rows[0] if rows else {
            "file_name": display_name,
            "file_url": public_url,
            "media_type": media_type,
        }

    def add_external_media(
        self,
        *,
        file_name: str,
        file_url: str,
        media_type: str = "",
        category: str = "",
        alt_text: str = "",
        caption: str = "",
    ) -> dict[str, Any]:
        url_clean = (file_url or "").strip()
        if not is_valid_http_url(url_clean):
            raise CMSValidationError("Please provide a valid URL starting with http:// or https://.")

        name_clean = (file_name or "").strip() or Path(urlparse(url_clean).path).name or "External Media"
        mt_clean = (media_type or "").strip().lower()
        if mt_clean not in VALID_MEDIA_TYPES:
            mt_clean = detect_media_type(url_clean)
            if mt_clean == "other":
                mt_clean = "video"

        payload = {
            "file_name": name_clean,
            "file_url": url_clean,
            "media_type": mt_clean,
            "category": (category or "").strip() or None,
            "mime_type": None,
            "alt_text": (alt_text or "").strip(),
            "caption": (caption or "").strip(),
            "is_external": True,
        }
        try:
            resp = self.client.table("media").insert(payload).execute()
        except Exception as exc:
            if _is_missing_schema_error(exc):
                try:
                    resp = (
                        self.client.table("media")
                        .insert({"file_name": name_clean, "file_url": url_clean})
                        .execute()
                    )
                except Exception as inner:
                    raise CMSDatabaseError(_extract_error_message(inner)) from inner
            else:
                raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        return rows[0] if rows else payload

    def _storage_path_from_url(self, file_url: str) -> str | None:
        marker = f"/storage/v1/object/public/{self.bucket}/"
        if marker in file_url:
            path = file_url.split(marker, 1)[1].split("?", 1)[0]
            return unquote(path)
        return None

    def delete_media(self, media_id: str) -> None:
        try:
            resp = (
                self.client.table("media")
                .select("id,file_url")
                .eq("id", media_id)
                .limit(1)
                .execute()
            )
            rows = resp.data or []
            if not rows:
                return
            file_url = rows[0].get("file_url") or ""
            storage_path = self._storage_path_from_url(file_url)
            if storage_path:
                try:
                    self.client.storage.from_(self.bucket).remove([storage_path])
                except Exception:
                    pass
            self.client.table("media").delete().eq("id", media_id).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    # ------------------------------------------------------------------
    # Roles, Users Management & Approval Workflow
    # ------------------------------------------------------------------
    def get_user_access(self, email: str) -> tuple[str, dict[str, bool], bool]:
        """Return (role, permissions, roles_table_ready) for the signed-in email."""
        email_clean = (email or "").strip().lower()
        if not email_clean:
            return "editor", normalize_permissions("editor"), True

        now = time.monotonic()
        with _CACHE_LOCK:
            cached = _ROLE_CACHE.get(email_clean)
            if cached and (now - cached[0]) < _ROLE_CACHE_TTL:
                return cached[1], dict(cached[2]), True

        try:
            rows = (
                self.client.table("user_roles")
                .select("role,permissions")
                .eq("email", email_clean)
                .limit(1)
                .execute()
            ).data or []
            if rows and rows[0].get("role") in VALID_ROLES:
                role = str(rows[0]["role"])
                perms = normalize_permissions(role, rows[0].get("permissions"))
            elif email_clean in DEFAULT_EDITOR_EMAILS:
                role = "editor"
                perms = normalize_permissions("editor")
            else:
                role = "editor"
                perms = normalize_permissions("editor")
        except Exception as exc:
            if _is_missing_schema_error(exc):
                # Fallback gracefully if permissions column or user_roles table isn't migrated yet
                fallback = "editor" if email_clean in DEFAULT_EDITOR_EMAILS else "admin"
                return fallback, normalize_permissions(fallback), False
            fallback = "editor" if email_clean in DEFAULT_EDITOR_EMAILS else "admin"
            return fallback, normalize_permissions(fallback), False

        with _CACHE_LOCK:
            _ROLE_CACHE[email_clean] = (now, role, dict(perms))
        return role, perms, True

    def get_user_role(self, email: str) -> tuple[str, bool]:
        """Backwards-compatible wrapper returning (role, roles_table_ready)."""
        role, _, ready = self.get_user_access(email)
        return role, ready

    def list_users(self) -> list[dict[str, Any]]:
        """List all registered CMS users, their roles, and normalized permissions."""
        try:
            resp = (
                self.client.table("user_roles")
                .select("*")
                .order("role")
                .order("email")
                .execute()
            )
            rows = resp.data or []
            for row in rows:
                row["permissions"] = normalize_permissions(
                    row.get("role", "editor"), row.get("permissions")
                )
            return rows
        except Exception as exc:
            if _is_missing_schema_error(exc):
                raise CMSSchemaUpgradeNeeded(
                    "user_roles table not found. Run supabase/migrations/20261229123500_roles_and_approvals.sql in Supabase SQL Editor."
                ) from exc
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def create_cms_user(
        self,
        *,
        email: str,
        full_name: str = "",
        role: str = "editor",
        password: str = "",
        permissions: dict[str, Any] | None = None,
        added_by: str = "",
    ) -> tuple[dict[str, Any], bool]:
        """Add a CMS user role with granular permissions (and Auth login if service role is set).

        Returns (user_role_row, auth_account_created).
        """
        email_clean = (email or "").strip().lower()
        if not email_clean or "@" not in email_clean:
            raise CMSValidationError("Please enter a valid email address.")
        role_clean = (role or "editor").strip().lower()
        if role_clean not in VALID_ROLES:
            raise CMSValidationError("Role must be 'admin', 'hr', or 'editor'.")

        clean_perms = normalize_permissions(role_clean, permissions)
        user_id: str | None = None
        auth_created = False

        if password:
            if len(password) < 6:
                raise CMSValidationError("Password must be at least 6 characters long.")
            if settings.has_service_role and create_client is not None:
                try:
                    admin_client = create_client(
                        settings.supabase_url, settings.supabase_service_role_key
                    )
                    res = admin_client.auth.admin.create_user(
                        {
                            "email": email_clean,
                            "password": password,
                            "email_confirm": True,
                            "user_metadata": {"full_name": (full_name or "").strip()},
                        }
                    )
                    created_user = getattr(res, "user", None)
                    user_id = getattr(created_user, "id", None) if created_user else None
                    auth_created = True
                except Exception as exc:
                    raise CMSDatabaseError(
                        f"Could not create Supabase Auth user: {_extract_error_message(exc)}"
                    ) from exc

        payload: dict[str, Any] = {
            "email": email_clean,
            "full_name": (full_name or "").strip() or email_clean.split("@", 1)[0].title(),
            "role": role_clean,
            "permissions": clean_perms,
            "added_by": (added_by or "").strip(),
        }
        if user_id:
            payload["user_id"] = user_id

        try:
            resp = (
                self.client.table("user_roles")
                .upsert(payload, on_conflict="email")
                .execute()
            )
        except Exception as exc:
            if _is_missing_schema_error(exc):
                raise CMSSchemaUpgradeNeeded(
                    "user_roles table not found. Run supabase/migrations/20261229123500_roles_and_approvals.sql in Supabase SQL Editor."
                ) from exc
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        invalidate_role_cache(email_clean)
        rows = resp.data or []
        result = rows[0] if rows else payload
        result["permissions"] = clean_perms
        return result, auth_created

    def update_user_role(
        self,
        role_id: str,
        new_role: str,
        permissions: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        role_clean = (new_role or "").strip().lower()
        if role_clean not in VALID_ROLES:
            raise CMSValidationError("Role must be 'admin', 'hr', or 'editor'.")
        clean_perms = normalize_permissions(role_clean, permissions)
        try:
            resp = (
                self.client.table("user_roles")
                .update(
                    {
                        "role": role_clean,
                        "permissions": clean_perms,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
                .eq("id", role_id)
                .execute()
            )
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        if rows:
            invalidate_role_cache(rows[0].get("email"))
        else:
            invalidate_role_cache()
        result = rows[0] if rows else {"id": role_id, "role": role_clean}
        result["permissions"] = clean_perms
        return result

    def delete_cms_user(self, role_id: str) -> None:
        try:
            rows = (
                self.client.table("user_roles")
                .select("email")
                .eq("id", role_id)
                .limit(1)
                .execute()
            ).data or []
            self.client.table("user_roles").delete().eq("id", role_id).execute()
            if rows:
                invalidate_role_cache(rows[0].get("email"))
            else:
                invalidate_role_cache()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def list_pending_approvals(self) -> dict[str, list[dict[str, Any]]]:
        """Fetch all draft Posts, Pages, and Content Blocks waiting for Admin approval."""

        def _q_posts() -> list[dict[str, Any]]:
            try:
                return (
                    self.client.table("posts")
                    .select("id,title,slug,author,category,status,updated_at")
                    .eq("status", "draft")
                    .order("updated_at", desc=True)
                    .execute()
                ).data or []
            except Exception:
                return []

        def _q_pages() -> list[dict[str, Any]]:
            try:
                return (
                    self.client.table("pages")
                    .select("id,title,slug,category,status,updated_at")
                    .eq("status", "draft")
                    .order("updated_at", desc=True)
                    .execute()
                ).data or []
            except Exception:
                return []

        def _q_blocks() -> list[dict[str, Any]]:
            try:
                return (
                    self.client.table("content_blocks")
                    .select("id,page_id,category,block_type,title,subtitle,status,updated_at")
                    .eq("status", "draft")
                    .order("updated_at", desc=True)
                    .execute()
                ).data or []
            except Exception:
                return []

        def _q_onboarding() -> list[dict[str, Any]]:
            try:
                return (
                    self.client.table("onboarding_candidates")
                    .select("*")
                    .eq("status", "pending_admin")
                    .order("updated_at", desc=True)
                    .execute()
                ).data or []
            except Exception:
                return []

        with ThreadPoolExecutor(max_workers=4) as pool:
            fp = pool.submit(_q_posts)
            fpg = pool.submit(_q_pages)
            fb = pool.submit(_q_blocks)
            fo = pool.submit(_q_onboarding)
            return {
                "posts": fp.result(),
                "pages": fpg.result(),
                "blocks": fb.result(),
                "onboarding": fo.result(),
            }

    def approve_item(self, kind: str, item_id: str) -> None:
        """Promote a draft post, page, or content_block to published (Admin only)."""
        table_map = {
            "post": "posts",
            "page": "pages",
            "block": "content_blocks",
        }
        table = table_map.get((kind or "").strip().lower())
        if not table:
            raise CMSValidationError("Invalid content type for approval.")
        try:
            self.client.table(table).update(
                {
                    "status": "published",
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
            ).eq("id", item_id).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    # ------------------------------------------------------------------
    # Employee Onboarding Candidates
    # ------------------------------------------------------------------
    ONBOARDING_DOC_EXTENSIONS = {".pdf", ".doc", ".docx", ".png", ".jpg", ".jpeg", ".webp"}

    def upload_onboarding_document(
        self,
        *,
        filename: str,
        content: bytes,
        content_type: str | None = None,
        folder: str = "onboarding",
    ) -> tuple[str, str]:
        """Upload an onboarding or signed document to Supabase Storage."""
        if not content:
            raise CMSValidationError("The selected document file is empty.")
        if len(content) > settings.max_upload_bytes:
            limit_mb = settings.max_upload_bytes // (1024 * 1024)
            raise CMSValidationError(f"Document exceeds the {limit_mb} MB upload limit.")

        ext = Path(filename or "").suffix.lower()
        if ext not in self.ONBOARDING_DOC_EXTENSIONS:
            allowed = ", ".join(sorted(e.lstrip(".") for e in self.ONBOARDING_DOC_EXTENSIONS))
            raise CMSValidationError(f"Unsupported document type. Allowed: {allowed}.")

        guessed_mime = (
            content_type
            or mimetypes.guess_type(filename)[0]
            or "application/octet-stream"
        ).split(";", 1)[0].strip().lower()
        if guessed_mime == "application/octet-stream":
            guessed_mime = mimetypes.guess_type(f"file{ext}")[0] or "application/octet-stream"

        storage_name, display_name = sanitize_filename(filename)
        storage_path = f"{folder.strip('/')}/{storage_name}"

        try:
            storage = self.client.storage.from_(self.bucket)
            storage.upload(
                path=storage_path,
                file=content,
                file_options={"content-type": guessed_mime, "upsert": "false"},
            )
            public_url_resp = storage.get_public_url(storage_path)
            if isinstance(public_url_resp, dict):
                public_url = (
                    public_url_resp.get("publicUrl")
                    or public_url_resp.get("public_url")
                    or ""
                )
            else:
                public_url = str(public_url_resp or "")
            if not public_url:
                public_url = (
                    f"{settings.supabase_url}/storage/v1/object/public/"
                    f"{quote(self.bucket)}/{quote(storage_path)}"
                )
            return display_name, public_url
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def list_onboarding_candidates(self) -> list[dict[str, Any]]:
        """List all onboarding candidates ordered newest first."""
        try:
            rows = (
                self.client.table("onboarding_candidates")
                .select("*")
                .order("created_at", desc=True)
                .execute()
            ).data or []
            return rows
        except Exception as exc:
            msg = _extract_error_message(exc)
            if "onboarding_candidates" in msg and (
                "does not exist" in msg.lower() or "schema cache" in msg.lower() or "pgrst205" in msg.lower()
            ):
                raise CMSValidationError(
                    "Onboarding table is not created yet. Run supabase/migrations/20261230222500_onboarding_candidates.sql in Supabase SQL Editor."
                ) from exc
            raise CMSDatabaseError(msg) from exc

    def get_onboarding_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        """Fetch a single onboarding candidate by ID."""
        try:
            rows = (
                self.client.table("onboarding_candidates")
                .select("*")
                .eq("id", candidate_id)
                .limit(1)
                .execute()
            ).data or []
            return rows[0] if rows else None
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def create_onboarding_candidate(
        self,
        *,
        full_name: str,
        email: str,
        doc_notes: str = "",
        documents_json: dict[str, Any] | None = None,
        sent_doc_name: str = "",
        sent_doc_url: str = "",
        email_sent: bool = False,
        added_by: str = "",
        status: str = "pending_admin",
    ) -> dict[str, Any]:
        """Add an intern onboarding request (defaults to 'pending_admin' for approval)."""
        name_clean = (full_name or "").strip()
        email_clean = (email or "").strip().lower()
        if not name_clean:
            raise CMSValidationError("Intern name is required.")
        if not email_clean or "@" not in email_clean:
            raise CMSValidationError("Please enter a valid intern email address.")

        payload: dict[str, Any] = {
            "full_name": name_clean[:120],
            "email": email_clean[:180],
            "status": status if status in {"pending_admin", "rejected", "processing", "active"} else "pending_admin",
            "doc_notes": (doc_notes or "").strip()[:10000],
            "documents_json": documents_json if isinstance(documents_json, dict) else {},
            "sent_doc_name": sent_doc_name[:180],
            "sent_doc_url": sent_doc_url,
            "email_sent": bool(email_sent),
            "added_by": (added_by or "").strip()[:180],
        }
        try:
            res = self.client.table("onboarding_candidates").insert(payload).execute()
            return (res.data or [payload])[0]
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def approve_onboarding_candidate(
        self,
        candidate_id: str,
        *,
        reviewed_by: str = "",
        email_sent: bool = False,
    ) -> dict[str, Any]:
        """Admin approves request -> moves to 'processing' and records email dispatch."""
        now_iso = datetime.now(timezone.utc).isoformat()
        payload = {
            "status": "processing",
            "admin_feedback": "",
            "reviewed_by": (reviewed_by or "").strip()[:180],
            "reviewed_at": now_iso,
            "email_sent": bool(email_sent),
            "updated_at": now_iso,
        }
        try:
            res = (
                self.client.table("onboarding_candidates")
                .update(payload)
                .eq("id", candidate_id)
                .execute()
            )
            return (res.data or [payload])[0]
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def reject_onboarding_candidate(
        self,
        candidate_id: str,
        *,
        feedback: str,
        reviewed_by: str = "",
    ) -> dict[str, Any]:
        """Admin rejects request with feedback -> sent back to HR as 'rejected'."""
        now_iso = datetime.now(timezone.utc).isoformat()
        payload = {
            "status": "rejected",
            "admin_feedback": (feedback or "").strip()[:2000],
            "reviewed_by": (reviewed_by or "").strip()[:180],
            "reviewed_at": now_iso,
            "updated_at": now_iso,
        }
        try:
            res = (
                self.client.table("onboarding_candidates")
                .update(payload)
                .eq("id", candidate_id)
                .execute()
            )
            return (res.data or [payload])[0]
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def resubmit_onboarding_candidate(
        self,
        candidate_id: str,
        *,
        full_name: str,
        email: str,
        doc_notes: str = "",
        documents_json: dict[str, Any] | None = None,
        sent_doc_name: str | None = None,
        sent_doc_url: str | None = None,
    ) -> dict[str, Any]:
        """HR edits a rejected/pending onboarding request and resubmits to Admin."""
        name_clean = (full_name or "").strip()
        email_clean = (email or "").strip().lower()
        if not name_clean:
            raise CMSValidationError("Intern name is required.")
        if not email_clean or "@" not in email_clean:
            raise CMSValidationError("Please enter a valid intern email address.")

        payload: dict[str, Any] = {
            "full_name": name_clean[:120],
            "email": email_clean[:180],
            "doc_notes": (doc_notes or "").strip()[:10000],
            "status": "pending_admin",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if isinstance(documents_json, dict):
            payload["documents_json"] = documents_json
        if sent_doc_name is not None and sent_doc_url is not None:
            payload["sent_doc_name"] = sent_doc_name[:180]
            payload["sent_doc_url"] = sent_doc_url

        try:
            res = (
                self.client.table("onboarding_candidates")
                .update(payload)
                .eq("id", candidate_id)
                .execute()
            )
            return (res.data or [payload])[0]
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def mark_onboarding_active(
        self,
        candidate_id: str,
        *,
        signed_doc_name: str,
        signed_doc_url: str,
        intern_info: str = "",
    ) -> dict[str, Any]:
        """Upload signed document & intern info -> flip status to 'active'."""
        now_iso = datetime.now(timezone.utc).isoformat()
        payload = {
            "status": "active",
            "signed_doc_name": signed_doc_name[:180],
            "signed_doc_url": signed_doc_url,
            "intern_info": (intern_info or "").strip()[:4000],
            "activated_at": now_iso,
            "updated_at": now_iso,
        }
        try:
            res = (
                self.client.table("onboarding_candidates")
                .update(payload)
                .eq("id", candidate_id)
                .execute()
            )
            return (res.data or [payload])[0]
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def update_active_onboarding_candidate(
        self, candidate_id: str, *, full_name: str, email: str, intern_info: str = ""
    ) -> dict[str, Any]:
        """Update the profile details of an active intern without changing onboarding status."""
        name_clean = (full_name or "").strip()
        email_clean = (email or "").strip().lower()
        if not name_clean:
            raise CMSValidationError("Intern name is required.")
        if not email_clean or "@" not in email_clean:
            raise CMSValidationError("Please enter a valid intern email address.")
        payload = {
            "full_name": name_clean[:120],
            "email": email_clean[:180],
            "intern_info": (intern_info or "").strip()[:4000],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            res = (
                self.client.table("onboarding_candidates")
                .update(payload)
                .eq("id", candidate_id)
                .eq("status", "active")
                .execute()
            )
            if not res.data:
                raise CMSValidationError("Active intern was not found.")
            return res.data[0]
        except CMSValidationError:
            raise
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def delete_onboarding_candidate(self, candidate_id: str) -> None:
        """Delete an onboarding candidate entry."""
        try:
            self.client.table("onboarding_candidates").delete().eq("id", candidate_id).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def sync_onboarding_portal_state(
        self,
        candidate_id: str,
        *,
        documents_json: dict[str, Any],
        full_name: str | None = None,
        email: str | None = None,
        intern_info: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """Persist self-service intern portal updates (signatures, uploads, submission) to Supabase."""
        now_iso = datetime.now(timezone.utc).isoformat()
        payload: dict[str, Any] = {
            "documents_json": documents_json,
            "updated_at": now_iso,
        }
        if full_name and full_name.strip():
            payload["full_name"] = full_name.strip()[:120]
        if email and "@" in email:
            payload["email"] = email.strip().lower()[:180]
        if intern_info is not None:
            payload["intern_info"] = intern_info.strip()[:4000]
        if status in {"processing", "active"}:
            payload["status"] = status
            if status == "active":
                payload["activated_at"] = now_iso
        try:
            res = (
                self.client.table("onboarding_candidates")
                .update(payload)
                .eq("id", candidate_id)
                .execute()
            )
            return (res.data or [payload])[0]
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def get_onboarding_portal_by_token(self, token: str) -> dict[str, Any] | None:
        """Lookup onboarding candidate by portal_token via SECURITY DEFINER RPC (anon-safe)."""
        try:
            res = self.client.rpc("get_onboarding_portal", {"p_token": token}).execute()
            rows = res.data or []
            return rows[0] if rows else None
        except Exception:
            return None

    def update_onboarding_portal_by_token(
        self,
        token: str,
        *,
        documents_json: dict[str, Any],
        full_name: str | None = None,
        email: str | None = None,
        intern_info: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any] | None:
        """Update onboarding candidate by portal_token via SECURITY DEFINER RPC (anon-safe)."""
        try:
            res = self.client.rpc(
                "update_onboarding_portal_data",
                {
                    "p_token": token,
                    "p_documents_json": documents_json,
                    "p_full_name": full_name,
                    "p_email": email,
                    "p_intern_info": intern_info,
                    "p_status": status,
                },
            ).execute()
            rows = res.data or []
            return rows[0] if rows else None
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Employee / Intern Offboarding
    # ------------------------------------------------------------------
    def list_offboarding_requests(self) -> list[dict[str, Any]]:
        try:
            rows = (
                self.client.table("offboarding_requests")
                .select("*")
                .order("updated_at", desc=True)
                .execute()
            ).data or []
            if rows:
                request_ids = [row["id"] for row in rows]
                certificates = (
                    self.client.table("generated_certificates")
                    .select("request_id,reference_id,status,delivery_status,current_version")
                    .in_("request_id", request_ids)
                    .execute()
                ).data or []
                by_request = {row["request_id"]: row for row in certificates}
                clearances = (
                    self.client.table("offboarding_clearances")
                    .select("request_id,department,status")
                    .in_("request_id", request_ids)
                    .execute()
                ).data or []
                clearances_by_request: dict[str, list[dict[str, Any]]] = {}
                for clearance in clearances:
                    clearances_by_request.setdefault(clearance["request_id"], []).append(clearance)
                for row in rows:
                    row["certificate"] = by_request.get(row["id"])
                    row["clearances"] = clearances_by_request.get(row["id"], [])
            return rows
        except Exception as exc:
            msg = _extract_error_message(exc)
            if "offboarding_requests" in msg.lower() and ("does not exist" in msg.lower() or "schema cache" in msg.lower() or "pgrst205" in msg.lower()):
                raise CMSValidationError(
                    "Offboarding tables are not installed yet. Run supabase/migrations/20261231120000_offboarding_portal.sql in Supabase SQL Editor."
                ) from exc
            raise CMSDatabaseError(msg) from exc

    def get_offboarding_request(self, request_id: str) -> dict[str, Any] | None:
        try:
            rows = (
                self.client.table("offboarding_requests")
                .select("*")
                .eq("id", request_id)
                .limit(1)
                .execute()
            ).data or []
            return rows[0] if rows else None
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def create_offboarding_request(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            rows = self.client.table("offboarding_requests").insert(payload).execute().data or []
            if not rows:
                raise CMSDatabaseError("Could not create the offboarding request.")
            return rows[0]
        except CMSDatabaseError:
            raise
        except Exception as exc:
            msg = _extract_error_message(exc)
            if "duplicate key" in msg.lower() or "unique constraint" in msg.lower():
                raise CMSValidationError("An offboarding request already exists for this intern.") from exc
            raise CMSDatabaseError(msg) from exc

    def update_offboarding_request(self, request_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        allowed = {
            "intern_snapshot", "last_working_day", "reason", "exit_remarks",
            "additional_comments", "handover_info", "status", "submitted_at",
            "admin_feedback", "approved_by", "approved_at", "final_verified_by",
            "final_verified_at", "updated_at",
        }
        clean = {key: value for key, value in payload.items() if key in allowed}
        clean["updated_at"] = datetime.now(timezone.utc).isoformat()
        try:
            rows = self.client.table("offboarding_requests").update(clean).eq("id", request_id).execute().data or []
            if not rows:
                raise CMSValidationError("Offboarding request was not found.")
            return rows[0]
        except CMSValidationError:
            raise
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def add_offboarding_approval(self, request_id: str, action: str, actor_email: str, comments: str = "") -> dict[str, Any]:
        payload = {"request_id": request_id, "action": action, "actor_email": actor_email, "comments": comments}
        try:
            return (self.client.table("offboarding_approvals").insert(payload).execute().data or [payload])[0]
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def add_offboarding_audit(self, request_id: str, actor_email: str, action: str, details: dict[str, Any] | None = None) -> None:
        payload = {"request_id": request_id, "actor_email": actor_email, "action": action, "details": details or {}}
        try:
            self.client.table("offboarding_audit_logs").insert(payload).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def start_offboarding_clearance(self, request_id: str, tasks: list[dict[str, Any]]) -> None:
        try:
            self.client.table("offboarding_checklists").upsert(
                [{"request_id": request_id, **task} for task in tasks],
                on_conflict="request_id,task_key", ignore_duplicates=True,
            ).execute()
            departments = sorted({task["department"] for task in tasks})
            self.client.table("offboarding_clearances").upsert(
                [{"request_id": request_id, "department": department} for department in departments],
                on_conflict="request_id,department", ignore_duplicates=True,
            ).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def list_offboarding_checklists(self, request_id: str) -> list[dict[str, Any]]:
        try:
            return (
                self.client.table("offboarding_checklists")
                .select("*")
                .eq("request_id", request_id)
                .order("created_at")
                .execute()
            ).data or []
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def update_offboarding_checklist(self, item_id: str, *, status: str, assigned_to: str, comments: str, completed_by: str) -> dict[str, Any]:
        payload = {
            "status": status,
            "assigned_to": (assigned_to or "").strip()[:180],
            "comments": (comments or "").strip()[:4000],
            "completed_by": completed_by if status == "complete" else "",
            "completed_at": datetime.now(timezone.utc).isoformat() if status == "complete" else None,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            rows = self.client.table("offboarding_checklists").update(payload).eq("id", item_id).execute().data or []
            if not rows:
                raise CMSValidationError("Clearance checklist item was not found.")
            item = rows[0]
            tasks = self.list_offboarding_checklists(item["request_id"])
            department_tasks = [task for task in tasks if task.get("department") == item.get("department")]
            department_complete = bool(department_tasks) and all(task.get("status") == "complete" for task in department_tasks)
            department_started = any(task.get("status") in {"complete", "in_progress"} for task in department_tasks)
            clearance_status = "complete" if department_complete else "in_progress" if department_started else "pending"
            self.client.table("offboarding_clearances").update({
                "status": clearance_status,
                "cleared_by": completed_by if department_complete else "",
                "completed_at": datetime.now(timezone.utc).isoformat() if department_complete else None,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }).eq("request_id", item["request_id"]).eq("department", item["department"]).execute()
            if tasks and all(task.get("status") == "complete" for task in tasks):
                self.client.table("offboarding_requests").update({
                    "status": "final_verification",
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }).eq("id", item["request_id"]).eq("status", "clearance_in_progress").execute()
            elif any(task.get("status") != "complete" for task in tasks):
                self.client.table("offboarding_requests").update({
                    "status": "clearance_in_progress",
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }).eq("id", item["request_id"]).eq("status", "final_verification").execute()
            return item
        except CMSValidationError:
            raise
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def get_offboarding_bundle(self, request_id: str) -> dict[str, Any] | None:
        request = self.get_offboarding_request(request_id)
        if not request:
            return None
        try:
            request["checklists"] = self.list_offboarding_checklists(request_id)
            request["clearances"] = (self.client.table("offboarding_clearances").select("*").eq("request_id", request_id).order("department").execute()).data or []
            request["approvals"] = (self.client.table("offboarding_approvals").select("*").eq("request_id", request_id).order("created_at", desc=True).execute()).data or []
            request["audit_logs"] = (self.client.table("offboarding_audit_logs").select("*").eq("request_id", request_id).order("created_at", desc=True).execute()).data or []
            exit_rows = (self.client.table("exit_interviews").select("*").eq("request_id", request_id).limit(1).execute()).data or []
            request["exit_interview"] = exit_rows[0] if exit_rows else None
            cert_rows = (self.client.table("generated_certificates").select("*").eq("request_id", request_id).limit(1).execute()).data or []
            request["certificate"] = cert_rows[0] if cert_rows else None
            if request["certificate"]:
                cert = request["certificate"]
                request["certificate_versions"] = (self.client.table("certificate_versions").select("*").eq("certificate_id", cert["id"]).order("version_number", desc=True).execute()).data or []
                request["email_logs"] = (self.client.table("offboarding_email_logs").select("*").eq("certificate_id", cert["id"]).order("attempted_at", desc=True).execute()).data or []
            else:
                request["certificate_versions"] = []
                request["email_logs"] = []
            return request
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def create_offboarding_certificate(self, request_id: str, reference_id: str, storage_path: str, data_snapshot: dict[str, Any], actor_email: str) -> dict[str, Any]:
        try:
            cert = (self.client.table("generated_certificates").insert({
                "request_id": request_id,
                "reference_id": reference_id,
                "current_version": 1,
                "status": "awaiting_hr_review",
            }).execute().data or [])[0]
            version = (self.client.table("certificate_versions").insert({
                "certificate_id": cert["id"], "version_number": 1,
                "storage_path": storage_path, "data_snapshot": data_snapshot,
                "generated_by": actor_email,
            }).execute().data or [])[0]
            self.update_offboarding_request(request_id, {"status": "certificate_awaiting_review"})
            return {"certificate": cert, "version": version}
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def add_certificate_version(self, certificate_id: str, version_number: int, storage_path: str, data_snapshot: dict[str, Any], actor_email: str, correction_note: str) -> dict[str, Any]:
        try:
            version = (self.client.table("certificate_versions").insert({
                "certificate_id": certificate_id, "version_number": version_number,
                "storage_path": storage_path, "data_snapshot": data_snapshot,
                "generated_by": actor_email, "correction_note": correction_note,
            }).execute().data or [])[0]
            self.client.table("generated_certificates").update({
                "current_version": version_number, "status": "awaiting_hr_review",
                "reviewed_by": "", "reviewed_at": None, "review_comments": "",
                "delivery_status": "not_sent", "last_email_error": "",
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }).eq("id", certificate_id).execute()
            return version
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def update_offboarding_certificate(self, certificate_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        clean = dict(payload)
        clean["updated_at"] = datetime.now(timezone.utc).isoformat()
        try:
            rows = self.client.table("generated_certificates").update(clean).eq("id", certificate_id).execute().data or []
            if not rows:
                raise CMSValidationError("Certificate record was not found.")
            return rows[0]
        except CMSValidationError:
            raise
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def claim_certificate_email_send(self, certificate_id: str) -> bool:
        try:
            rows = self.client.table("generated_certificates").select("status,delivery_status,updated_at").eq("id", certificate_id).limit(1).execute().data or []
            if not rows or rows[0].get("status") != "approved":
                return False
            current_state = rows[0].get("delivery_status")
            if current_state == "sending":
                try:
                    updated = datetime.fromisoformat(str(rows[0].get("updated_at", "")).replace("Z", "+00:00"))
                except ValueError:
                    return False
                if updated.tzinfo is None:
                    updated = updated.replace(tzinfo=timezone.utc)
                if (datetime.now(timezone.utc) - updated).total_seconds() < 600:
                    return False
            if current_state not in {"not_sent", "failed", "sending"}:
                return False
            rows = self.client.table("generated_certificates").update({
                "delivery_status": "sending", "last_email_error": "",
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }).eq("id", certificate_id).eq("status", "approved").eq("delivery_status", current_state).execute().data or []
            return bool(rows)
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def mark_offboarding_certificate_sent(self, request_id: str, certificate_id: str, sent_at: str) -> None:
        try:
            self.client.rpc("record_offboarding_certificate_sent", {
                "p_request_id": request_id,
                "p_certificate_id": certificate_id,
                "p_sent_at": sent_at,
            }).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def add_offboarding_email_log(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return (self.client.table("offboarding_email_logs").insert(payload).execute().data or [payload])[0]
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def update_offboarding_email_log(self, log_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            rows = self.client.table("offboarding_email_logs").update(payload).eq("id", log_id).execute().data or []
            if not rows:
                raise CMSValidationError("Offboarding email log was not found.")
            return rows[0]
        except CMSValidationError:
            raise
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def save_offboarding_exit_interview(self, request_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        row = {"request_id": request_id, **payload, "updated_at": datetime.now(timezone.utc).isoformat()}
        try:
            return (self.client.table("exit_interviews").upsert(row, on_conflict="request_id").execute().data or [row])[0]
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def upload_offboarding_certificate(self, path: str, content: bytes) -> None:
        try:
            self.client.storage.from_("offboarding-certificates").upload(
                path=path,
                file=content,
                file_options={"content-type": "application/pdf", "upsert": "false"},
            )
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def download_offboarding_certificate(self, path: str) -> bytes:
        try:
            result = self.client.storage.from_("offboarding-certificates").download(path)
            return bytes(result)
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def complete_offboarding(self, request_id: str, completed_by: str) -> None:
        try:
            self.client.rpc("complete_offboarding_request", {
                "p_request_id": request_id,
                "p_completed_by": completed_by,
            }).execute()
        except Exception as exc:
            raise CMSValidationError(_extract_error_message(exc)) from exc
