"""Application configuration loaded securely from environment variables."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    """Runtime settings for the CMS web dashboard."""

    supabase_url: str
    supabase_key: str
    supabase_service_role_key: str
    storage_bucket: str
    session_secret: str
    session_cookie_name: str
    cookie_secure: bool
    max_upload_bytes: int
    app_name: str = "PulseCMS"

    @property
    def is_configured(self) -> bool:
        """Return True when required Supabase credentials are present."""
        return bool(self.supabase_url and self.supabase_key)

    @property
    def has_service_role(self) -> bool:
        """Return True when server-side admin user creation is enabled."""
        return bool(self.supabase_url and self.supabase_service_role_key)


def load_settings() -> Settings:
    """Read configuration from environment variables."""
    supabase_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    supabase_key = os.getenv("SUPABASE_KEY", "").strip()
    supabase_service_role_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    storage_bucket = os.getenv("SUPABASE_STORAGE_BUCKET", "media").strip() or "media"

    # Persist a secret in .env for production; fallback keeps local dev working across reloads.
    session_secret = os.getenv("SESSION_SECRET", "").strip() or secrets.token_urlsafe(32)
    cookie_secure = os.getenv("COOKIE_SECURE", "false").strip().lower() in {
        "1",
        "true",
        "yes",
    }

    try:
        max_upload_mb = int(os.getenv("MAX_UPLOAD_MB", "50"))
    except ValueError:
        max_upload_mb = 50

    return Settings(
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        supabase_service_role_key=supabase_service_role_key,
        storage_bucket=storage_bucket,
        session_secret=session_secret,
        session_cookie_name="pulsecms_session",
        cookie_secure=cookie_secure,
        max_upload_bytes=max(1, max_upload_mb) * 1024 * 1024,
    )


settings = load_settings()
