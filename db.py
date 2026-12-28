"""Supabase data access and authentication helpers for PulseCMS."""

from __future__ import annotations

import mimetypes
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlparse

from config import settings

try:
    from supabase import Client, ClientOptions, create_client
except ImportError:  # pragma: no cover - surfaced clearly at runtime
    Client = Any  # type: ignore[assignment,misc]
    ClientOptions = None  # type: ignore[assignment]
    create_client = None  # type: ignore[assignment]


VALID_STATUSES = {"draft", "published"}
ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
ALLOWED_IMAGE_MIMES = {
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
    "image/svg+xml",
}


class CMSDatabaseError(Exception):
    """Raised when a Supabase request fails with a user-actionable message."""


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
    stem = re.sub(r"[^a-zA-Z0-9._-]+", "-", Path(raw_name).stem).strip("-._") or "image"
    display_name = f"{stem}{ext}"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    storage_name = f"{stamp}-{uuid.uuid4().hex[:8]}-{stem}{ext}"
    return storage_name, display_name


def _extract_error_message(exc: Exception) -> str:
    """Extract a concise, human-readable message from Supabase/PostgREST errors."""
    message = getattr(exc, "message", None)
    details = getattr(exc, "details", None)
    code = getattr(exc, "code", None)
    if message:
        parts = [str(message)]
        if details and str(details) != str(message):
            parts.append(str(details))
        text = " — ".join(parts)
        if code == "23505" or "duplicate key" in text.lower():
            return "A record with that unique slug or name already exists."
        if code == "42P01" or "does not exist" in text.lower():
            return (
                "Database table not found. Run supabase/schema.sql in your "
                "Supabase SQL Editor first."
            )
        if "row-level security" in text.lower():
            return (
                "Permission denied by Row Level Security (RLS). "
                "Sign in again or review the policies in supabase/schema.sql."
            )
        return text
    raw = str(exc)
    if "duplicate key" in raw.lower():
        return "A record with that unique slug or name already exists."
    if "row-level security" in raw.lower():
        return (
            "Permission denied by Row Level Security (RLS). "
            "Sign in again or review the policies in supabase/schema.sql."
        )
    if "bucket not found" in raw.lower():
        return (
            f"Storage bucket '{settings.storage_bucket}' was not found. "
            "Create a public bucket with that name in Supabase Storage or run supabase/schema.sql."
        )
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
    """Create a fresh anonymous Supabase client for Auth operations."""
    _ensure_sdk_ready()
    return create_client(settings.supabase_url, settings.supabase_key)


def get_authenticated_client(access_token: str) -> Client:
    """Create a Supabase client scoped to the signed-in admin user's JWT.

    This allows PostgreSQL Row Level Security (RLS) and Storage policies to
    enforce authenticated access while using the safe public anon key.
    """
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
    # Explicitly attach JWT to PostgREST as well so all supabase-py v2.x releases honor it.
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
    except CMSDatabaseError:
        raise
    except CMSAuthError:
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
        # Cookie will still be cleared locally even if the remote token is already expired.
        pass


class CMSRepository:
    """Repository encapsulating all CMS CRUD operations against Supabase."""

    def __init__(self, client: Client, bucket: str | None = None) -> None:
        self.client = client
        self.bucket = bucket or settings.storage_bucket

    # ------------------------------------------------------------------
    # Overview / Metrics
    # ------------------------------------------------------------------
    def get_overview(self, recent_limit: int = 6) -> dict[str, Any]:
        """Fetch dashboard KPI counts, recent posts, and recent media."""
        try:
            posts_resp = (
                self.client.table("posts")
                .select(
                    "id,title,slug,author,status,category,featured_image_url,created_at,updated_at"
                )
                .order("updated_at", desc=True)
                .execute()
            )
            categories_resp = (
                self.client.table("categories").select("id,name,slug").execute()
            )
            media_resp = (
                self.client.table("media")
                .select("id,file_name,file_url,uploaded_at")
                .order("uploaded_at", desc=True)
                .limit(6)
                .execute()
            )
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        posts = posts_resp.data or []
        categories = categories_resp.data or []
        media = media_resp.data or []

        total_posts = len(posts)
        published_posts = sum(1 for p in posts if p.get("status") == "published")
        draft_posts = sum(1 for p in posts if p.get("status") == "draft")

        return {
            "metrics": {
                "total_posts": total_posts,
                "published_posts": published_posts,
                "draft_posts": draft_posts,
                "total_categories": len(categories),
                "published_ratio": (
                    round((published_posts / total_posts) * 100) if total_posts else 0
                ),
            },
            "recent_posts": posts[:recent_limit],
            "recent_media": media,
            "categories_map": {c["slug"]: c["name"] for c in categories if c.get("slug")},
        }

    # ------------------------------------------------------------------
    # Posts CRUD
    # ------------------------------------------------------------------
    def list_posts(
        self,
        search: str = "",
        status: str = "",
        category: str = "",
    ) -> list[dict[str, Any]]:
        """List posts with optional search, status, and category filters."""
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
        """Retrieve a single post by UUID."""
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
        if image_url_clean:
            parsed = urlparse(image_url_clean)
            if parsed.scheme not in {"http", "https"}:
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
        """Insert a new post into Supabase."""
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
        """Update an existing post in Supabase."""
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
        """Delete a post by UUID."""
        try:
            self.client.table("posts").delete().eq("id", post_id).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    # ------------------------------------------------------------------
    # Categories CRUD
    # ------------------------------------------------------------------
    def list_categories(self, include_counts: bool = False) -> list[dict[str, Any]]:
        """List all categories ordered alphabetically by name."""
        try:
            resp = self.client.table("categories").select("*").order("name").execute()
            categories = resp.data or []
            if include_counts and categories:
                posts_resp = self.client.table("posts").select("category").execute()
                counts: dict[str, int] = {}
                for row in posts_resp.data or []:
                    key = row.get("category")
                    if key:
                        counts[key] = counts.get(key, 0) + 1
                for cat in categories:
                    cat["post_count"] = counts.get(cat.get("slug", ""), 0)
            return categories
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    def create_category(self, name: str, slug: str = "") -> dict[str, Any]:
        """Create a new category."""
        name_clean = (name or "").strip()
        if not name_clean:
            raise CMSValidationError("Category name is required.")
        slug_clean = slugify(slug or name_clean, fallback="category")
        try:
            resp = (
                self.client.table("categories")
                .insert({"name": name_clean, "slug": slug_clean})
                .execute()
            )
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        return rows[0] if rows else {"name": name_clean, "slug": slug_clean}

    def update_category(self, category_id: str, name: str, slug: str = "") -> dict[str, Any]:
        """Update a category's name and slug (cascades to posts via FK)."""
        name_clean = (name or "").strip()
        if not name_clean:
            raise CMSValidationError("Category name is required.")
        slug_clean = slugify(slug or name_clean, fallback="category")
        try:
            resp = (
                self.client.table("categories")
                .update({"name": name_clean, "slug": slug_clean})
                .eq("id", category_id)
                .execute()
            )
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        rows = resp.data or []
        return rows[0] if rows else {"id": category_id, "name": name_clean, "slug": slug_clean}

    def delete_category(self, category_id: str) -> None:
        """Delete a category (posts referencing it become uncategorized)."""
        try:
            self.client.table("categories").delete().eq("id", category_id).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

    # ------------------------------------------------------------------
    # Media Library & Supabase Storage
    # ------------------------------------------------------------------
    def list_media(self) -> list[dict[str, Any]]:
        """List all uploaded media records ordered newest first."""
        try:
            resp = (
                self.client.table("media")
                .select("*")
                .order("uploaded_at", desc=True)
                .execute()
            )
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        return resp.data or []

    def upload_media(
        self,
        *,
        filename: str,
        content: bytes,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        """Validate, upload an image to Supabase Storage, and record it in `media`."""
        if not content:
            raise CMSValidationError("The selected file is empty.")
        if len(content) > settings.max_upload_bytes:
            limit_mb = settings.max_upload_bytes // (1024 * 1024)
            raise CMSValidationError(f"File exceeds the {limit_mb} MB upload limit.")

        ext = Path(filename or "").suffix.lower()
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            allowed = ", ".join(sorted(e.lstrip(".") for e in ALLOWED_IMAGE_EXTENSIONS))
            raise CMSValidationError(f"Unsupported file type. Allowed: {allowed}.")

        guessed_mime = content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
        if guessed_mime == "application/octet-stream":
            guessed_mime = mimetypes.guess_type(f"file{ext}")[0] or "image/png"
        if guessed_mime not in ALLOWED_IMAGE_MIMES:
            raise CMSValidationError("Only valid image files can be uploaded.")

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
            resp = (
                self.client.table("media")
                .insert({"file_name": display_name, "file_url": public_url})
                .execute()
            )
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        rows = resp.data or []
        return rows[0] if rows else {"file_name": display_name, "file_url": public_url}

    def _storage_path_from_url(self, file_url: str) -> str | None:
        marker = f"/storage/v1/object/public/{self.bucket}/"
        if marker in file_url:
            path = file_url.split(marker, 1)[1].split("?", 1)[0]
            return unquote(path)
        return None

    def delete_media(self, media_id: str) -> None:
        """Delete a media record and remove its object from Supabase Storage."""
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
                    # Continue deleting DB metadata even if the object was already removed.
                    pass
            self.client.table("media").delete().eq("id", media_id).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
