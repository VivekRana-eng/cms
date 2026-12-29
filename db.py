"""Supabase data access and authentication helpers for PulseCMS."""

from __future__ import annotations

import mimetypes
import re
import uuid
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


def get_video_embed_url(url: str | None) -> str | None:
    """Convert YouTube/Vimeo/Loom share URLs into safe embed URLs, else None."""
    if not url:
        return None
    raw = url.strip()
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        return None
    host = (parsed.netloc or "").lower().removeprefix("www.")

    if host in {"youtube.com", "m.youtube.com"}:
        if parsed.path == "/watch":
            vid = parse_qs(parsed.query).get("v", [""])[0]
            if vid:
                return f"https://www.youtube.com/embed/{quote(vid)}"
        if parsed.path.startswith("/shorts/") or parsed.path.startswith("/embed/"):
            vid = parsed.path.split("/", 2)[2].split("/", 1)[0]
            if vid:
                return f"https://www.youtube.com/embed/{quote(vid)}"
    elif host == "youtu.be":
        vid = parsed.path.strip("/").split("/", 1)[0]
        if vid:
            return f"https://www.youtube.com/embed/{quote(vid)}"
    elif host == "vimeo.com":
        vid = parsed.path.strip("/").split("/", 1)[0]
        if vid.isdigit():
            return f"https://player.vimeo.com/video/{vid}"
    elif host == "player.vimeo.com" and parsed.path.startswith("/video/"):
        return raw
    elif host in {"loom.com", "www.loom.com"} and "/share/" in parsed.path:
        vid = parsed.path.split("/share/", 1)[1].split("/", 1)[0]
        if vid:
            return f"https://www.loom.com/embed/{quote(vid)}"
    return None


def is_valid_http_url(url: str | None) -> bool:
    if not url:
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _is_missing_schema_error(exc: Exception) -> bool:
    code = str(getattr(exc, "code", "") or "")
    text = f"{getattr(exc, 'message', '')} {exc}".lower()
    return (
        code in {"42P01", "PGRST205", "42703", "PGRST204"}
        or "could not find the table" in text
        or "does not exist" in text
        or ("column" in text and "does not exist" in text)
        or "could not find the" in text and "schema cache" in text
    )


def _extract_error_message(exc: Exception) -> str:
    """Extract a concise, human-readable message from Supabase/PostgREST errors."""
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
    """Create a fresh anonymous Supabase client for Auth or public read-only API."""
    _ensure_sdk_ready()
    return create_client(settings.supabase_url, settings.supabase_key)


def get_authenticated_client(access_token: str) -> Client:
    """Create a Supabase client scoped to the signed-in admin user's JWT."""
    _ensure_sdk_ready()
    if ClientOptions is not None:
        options = ClientOptions(
            headers={"Authorization": f"Bearer {access_token}"},
            persist_session=False,
            auto_refresh_token=False,
        )
        client = create_client(settings.supabase_url, settings.supabase_key, options=options)
    else:  # pragma: no cover - legacy fallback
        client = create_client(settings.supabase_url, settings.supabase_key)
    try:
        client.postgrest.auth(access_token)
    except Exception:
        pass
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
        client = get_base_client()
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
        client = get_base_client()
        response = client.auth.refresh_session(refresh_token)
        return _session_from_response(response)
    except Exception as exc:
        raise CMSAuthError("Session expired. Please sign in again.") from exc


def sign_out_admin(access_token: str) -> None:
    """Best-effort sign out on Supabase Auth."""
    if not access_token or not settings.is_configured or create_client is None:
        return
    try:
        client = get_authenticated_client(access_token)
        client.auth.sign_out()
    except Exception:
        pass


class CMSRepository:
    """Repository encapsulating all PulseCMS CRUD operations against Supabase."""

    def __init__(self, client: Client, bucket: str | None = None) -> None:
        self.client = client
        self.bucket = bucket or settings.storage_bucket

    # ------------------------------------------------------------------
    # Safe category helpers (backwards-compatible with older schema)
    # ------------------------------------------------------------------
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

    def list_categories(self, include_counts: bool = False) -> list[dict[str, Any]]:
        """List all categories ordered by sort_order then name."""
        try:
            resp = self.client.table("categories").select("*").execute()
            categories = resp.data or []
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        for cat in categories:
            cat.setdefault("description", "")
            cat.setdefault("section_type", "general")
            cat.setdefault("sort_order", 0)
            cat.setdefault("post_count", 0)
            cat.setdefault("block_count", 0)
            cat.setdefault("media_count", 0)

        if include_counts and categories:
            try:
                posts_resp = self.client.table("posts").select("category").execute()
                for row in posts_resp.data or []:
                    key = row.get("category")
                    if key:
                        for cat in categories:
                            if cat.get("slug") == key:
                                cat["post_count"] += 1
            except Exception:
                pass

            try:
                blocks_resp = self.client.table("content_blocks").select("category").execute()
                for row in blocks_resp.data or []:
                    key = row.get("category")
                    if key:
                        for cat in categories:
                            if cat.get("slug") == key:
                                cat["block_count"] += 1
            except Exception:
                pass

            try:
                media_resp = self.client.table("media").select("category").execute()
                for row in media_resp.data or []:
                    key = row.get("category")
                    if key:
                        for cat in categories:
                            if cat.get("slug") == key:
                                cat["media_count"] += 1
            except Exception:
                pass

        return self._sort_categories(categories)

    def get_category_by_slug(self, slug: str) -> dict[str, Any] | None:
        """Fetch a single category by slug."""
        try:
            resp = (
                self.client.table("categories")
                .select("*")
                .eq("slug", slug)
                .limit(1)
                .execute()
            )
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        if not rows:
            return None
        cat = rows[0]
        cat.setdefault("description", "")
        cat.setdefault("section_type", "general")
        cat.setdefault("sort_order", 0)
        return cat

    def create_category(
        self,
        name: str,
        slug: str = "",
        description: str = "",
        section_type: str = "general",
        sort_order: int = 0,
    ) -> dict[str, Any]:
        """Create a new dynamic website category."""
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
                # Fallback for legacy 3-column categories table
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
        """Update a category's name, slug, description, and type."""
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
        rows = resp.data or []
        return rows[0] if rows else {"id": category_id, **payload}

    def delete_category(self, category_id: str) -> None:
        """Delete a category (linked posts, pages, blocks, and media become uncategorized)."""
        try:
            self.client.table("categories").delete().eq("id", category_id).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    # ------------------------------------------------------------------
    # Overview / Metrics
    # ------------------------------------------------------------------
    def get_overview(self, recent_limit: int = 6) -> dict[str, Any]:
        """Fetch dashboard KPI counts across pages, sections, text, images, videos, and posts."""
        schema_upgrade_needed = False

        categories = self.list_categories(include_counts=True)
        posts: list[dict[str, Any]] = []
        pages: list[dict[str, Any]] = []
        blocks: list[dict[str, Any]] = []
        media: list[dict[str, Any]] = []

        try:
            posts_resp = (
                self.client.table("posts")
                .select(
                    "id,title,slug,author,status,category,featured_image_url,created_at,updated_at"
                )
                .order("updated_at", desc=True)
                .execute()
            )
            posts = posts_resp.data or []
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        try:
            media_resp = (
                self.client.table("media")
                .select("*")
                .order("uploaded_at", desc=True)
                .execute()
            )
            media = media_resp.data or []
            for item in media:
                item.setdefault(
                    "media_type",
                    detect_media_type(item.get("file_url") or item.get("file_name") or ""),
                )
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        try:
            pages_resp = (
                self.client.table("pages")
                .select("*")
                .order("updated_at", desc=True)
                .execute()
            )
            pages = pages_resp.data or []
        except Exception as exc:
            if _is_missing_schema_error(exc):
                schema_upgrade_needed = True
            else:
                raise CMSDatabaseError(_extract_error_message(exc)) from exc

        try:
            blocks_resp = (
                self.client.table("content_blocks")
                .select("id,page_id,category,block_type,title,status,updated_at")
                .order("updated_at", desc=True)
                .execute()
            )
            blocks = blocks_resp.data or []
        except Exception as exc:
            if _is_missing_schema_error(exc):
                schema_upgrade_needed = True
            else:
                raise CMSDatabaseError(_extract_error_message(exc)) from exc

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
        """List dynamic website pages with optional filters."""
        try:
            query = (
                self.client.table("pages")
                .select("*")
                .order("sort_order")
                .order("updated_at", desc=True)
            )
            status_clean = (status or "").strip().lower()
            if status_clean in VALID_STATUSES:
                query = query.eq("status", status_clean)
            cat_clean = (category or "").strip()
            if cat_clean:
                query = query.eq("category", cat_clean)
            resp = query.execute()
        except Exception as exc:
            if _is_missing_schema_error(exc):
                raise CMSSchemaUpgradeNeeded(
                    "Dynamic pages table not found. Run supabase/migrations/20261229113000_dynamic_cms_upgrade.sql in Supabase SQL Editor."
                ) from exc
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        pages = resp.data or []
        if include_block_counts and pages:
            try:
                blocks_resp = self.client.table("content_blocks").select("page_id,block_type").execute()
                counts: dict[str, int] = {}
                for row in blocks_resp.data or []:
                    pid = row.get("page_id")
                    if pid:
                        counts[pid] = counts.get(pid, 0) + 1
                for p in pages:
                    p["block_count"] = counts.get(p.get("id", ""), 0)
            except Exception:
                for p in pages:
                    p["block_count"] = 0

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
    # Content Blocks CRUD (Pages & Category Sections)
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
        """List content blocks ordered by sort_order then created_at."""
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

        blocks = resp.data or []
        q = (search or "").strip().lower()
        if q:
            blocks = [
                b
                for b in blocks
                if q in (b.get("title") or "").lower()
                or q in (b.get("subtitle") or "").lower()
                or q in (b.get("content") or "").lower()
                or q in (b.get("category") or "").lower()
            ]
        return blocks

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
            blocks = self.list_blocks(page_id=page_id, category=category if not page_id else None)
            if not blocks:
                return 1
            return max(int(b.get("sort_order") or 0) for b in blocks) + 1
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
        block = self.get_block(block_id)
        if not block:
            return None
        next_status = "draft" if block.get("status") == "published" else "published"
        try:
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
        rows = resp.data or []
        return rows[0] if rows else {**block, "status": next_status}

    def move_block(
        self,
        block_id: str,
        direction: str,
        *,
        scope_page_id: str | None = None,
        scope_category: str | None = None,
    ) -> None:
        """Swap sort_order of a block with its neighbor in the same page or category."""
        siblings = self.list_blocks(
            page_id=scope_page_id,
            category=scope_category if not scope_page_id else None,
        )
        idx = next((i for i, b in enumerate(siblings) if b.get("id") == block_id), -1)
        if idx == -1:
            return
        swap_idx = idx - 1 if direction == "up" else idx + 1
        if swap_idx < 0 or swap_idx >= len(siblings):
            return

        # Normalize sort order values cleanly first to avoid equal-order ties.
        for pos, item in enumerate(siblings, start=1):
            item["_new_order"] = pos
        siblings[idx]["_new_order"], siblings[swap_idx]["_new_order"] = (
            siblings[swap_idx]["_new_order"],
            siblings[idx]["_new_order"],
        )

        try:
            for item in (siblings[idx], siblings[swap_idx]):
                self.client.table("content_blocks").update(
                    {"sort_order": item["_new_order"]}
                ).eq("id", item["id"]).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def delete_block(self, block_id: str) -> None:
        try:
            self.client.table("content_blocks").delete().eq("id", block_id).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    # ------------------------------------------------------------------
    # Posts CRUD (Blog / Articles — kept intact)
    # ------------------------------------------------------------------
    def list_posts(
        self,
        search: str = "",
        status: str = "",
        category: str = "",
    ) -> list[dict[str, Any]]:
        try:
            query = self.client.table("posts").select("*").order("updated_at", desc=True)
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
    # Media Library (Images, Videos, Documents & External Video URLs)
    # ------------------------------------------------------------------
    def list_media(
        self,
        *,
        media_type: str = "",
        category: str = "",
        search: str = "",
    ) -> list[dict[str, Any]]:
        """List uploaded and external media items ordered newest first."""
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

        mt_clean = (media_type or "").strip().lower()
        if mt_clean in VALID_MEDIA_TYPES:
            items = [i for i in items if (i.get("media_type") or "") == mt_clean]

        cat_clean = (category or "").strip()
        if cat_clean:
            items = [i for i in items if (i.get("category") or "") == cat_clean]

        q = (search or "").strip().lower()
        if q:
            items = [
                i
                for i in items
                if q in (i.get("file_name") or "").lower()
                or q in (i.get("caption") or "").lower()
                or q in (i.get("alt_text") or "").lower()
            ]
        return items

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
        """Validate, upload an image/video/document to Supabase Storage, and record in `media`."""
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
        """Save an external image or video URL (YouTube, Vimeo, direct MP4, CDN)."""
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
        """Delete a media record and remove its object from Supabase Storage if hosted there."""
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
