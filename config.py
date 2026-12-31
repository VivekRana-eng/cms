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
    app_name: str = "F13CMS"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_pass: str = ""
    smtp_from: str = ""
    gmail_sender_email: str = "hr.f13.cms@gmail.com"
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""

    @property
    def is_configured(self) -> bool:
        """Return True when required Supabase credentials are present."""
        return bool(self.supabase_url and self.supabase_key)

    @property
    def has_service_role(self) -> bool:
        """Return True when server-side admin user creation is enabled."""
        return bool(self.supabase_url and self.supabase_service_role_key)

    @property
    def has_smtp(self) -> bool:
        """Return True when SMTP email credentials are configured."""
        return bool(self.smtp_host and self.smtp_user and self.smtp_pass)

    @property
    def has_google_oauth(self) -> bool:
        """Return True when Google OAuth client credentials are configured."""
        return bool(self.google_client_id and self.google_client_secret)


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

    try:
        smtp_port = int(os.getenv("SMTP_PORT", "587"))
    except ValueError:
        smtp_port = 587

    gmail_sender_email = os.getenv("GMAIL_SENDER_EMAIL", "").strip() or "hr.f13.cms@gmail.com"
    smtp_pass = os.getenv("SMTP_PASS", "").strip() or os.getenv("GMAIL_APP_PASSWORD", "").strip()
    smtp_host = os.getenv("SMTP_HOST", "").strip() or ("smtp.gmail.com" if smtp_pass else "")
    smtp_user = os.getenv("SMTP_USER", "").strip() or (gmail_sender_email if smtp_pass else "")
    smtp_from = os.getenv("SMTP_FROM", "").strip() or (gmail_sender_email if smtp_pass else "")

    return Settings(
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        supabase_service_role_key=supabase_service_role_key,
        storage_bucket=storage_bucket,
        session_secret=session_secret,
        session_cookie_name="f13cms_session",
        cookie_secure=cookie_secure,
        max_upload_bytes=max(1, max_upload_mb) * 1024 * 1024,
        smtp_host=smtp_host,
        smtp_port=smtp_port,
        smtp_user=smtp_user,
        smtp_pass=smtp_pass,
        smtp_from=smtp_from,
        gmail_sender_email=gmail_sender_email,
        google_client_id=os.getenv("GOOGLE_CLIENT_ID", "").strip(),
        google_client_secret=os.getenv("GOOGLE_CLIENT_SECRET", "").strip(),
        google_redirect_uri=os.getenv("GOOGLE_REDIRECT_URI", "").strip(),
    )


settings = load_settings()
