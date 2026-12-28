"""Automated smoke & unit tests for PulseCMS (Supabase mocked)."""

from __future__ import annotations

import time
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import app as cms_app
import db as cms_db
from db import AuthSession, CMSValidationError


class FakeRepository:
    """In-memory fake matching CMSRepository for isolated route tests."""

    def __init__(self, client: Any = None, bucket: str | None = None) -> None:
        self.posts = [
            {
                "id": "post-1",
                "title": "Welcome to PulseCMS",
                "slug": "welcome-to-pulsecms",
                "content": "# Hello\n\nThis is **bold**.\n\n<script>alert(1)</script>",
                "author": "Admin",
                "status": "published",
                "category": "general",
                "featured_image_url": "https://example.supabase.co/storage/v1/object/public/media/hero.png",
                "created_at": "2026-12-01T10:00:00+00:00",
                "updated_at": "2026-12-10T12:30:00+00:00",
            },
            {
                "id": "post-2",
                "title": "Draft Roadmap",
                "slug": "draft-roadmap",
                "content": "Work in progress",
                "author": "Editor",
                "status": "draft",
                "category": "engineering",
                "featured_image_url": None,
                "created_at": "2026-12-05T10:00:00+00:00",
                "updated_at": "2026-12-11T09:15:00+00:00",
            },
        ]
        self.categories = [
            {"id": "cat-1", "name": "General", "slug": "general", "post_count": 1},
            {"id": "cat-2", "name": "Engineering", "slug": "engineering", "post_count": 1},
        ]
        self.media = [
            {
                "id": "med-1",
                "file_name": "hero.png",
                "file_url": "https://example.supabase.co/storage/v1/object/public/media/hero.png",
                "uploaded_at": "2026-12-01T10:00:00+00:00",
            }
        ]

    def get_overview(self, recent_limit: int = 6) -> dict[str, Any]:
        return {
            "metrics": {
                "total_posts": len(self.posts),
                "published_posts": 1,
                "draft_posts": 1,
                "total_categories": len(self.categories),
                "published_ratio": 50,
            },
            "recent_posts": self.posts[:recent_limit],
            "recent_media": self.media,
            "categories_map": {c["slug"]: c["name"] for c in self.categories},
        }

    def list_posts(self, search: str = "", status: str = "", category: str = "") -> list[dict[str, Any]]:
        rows = self.posts
        if status:
            rows = [p for p in rows if p["status"] == status]
        if category:
            rows = [p for p in rows if p["category"] == category]
        if search:
            q = search.lower()
            rows = [p for p in rows if q in p["title"].lower() or q in p["slug"].lower()]
        return rows

    def get_post(self, post_id: str) -> dict[str, Any] | None:
        return next((p for p in self.posts if p["id"] == post_id), None)

    def create_post(self, **kwargs: Any) -> dict[str, Any]:
        if not kwargs.get("title", "").strip():
            raise CMSValidationError("Post title is required.")
        item = {"id": "post-3", **kwargs}
        self.posts.append(item)
        return item

    def update_post(self, post_id: str, **kwargs: Any) -> dict[str, Any]:
        return {"id": post_id, **kwargs}

    def delete_post(self, post_id: str) -> None:
        self.posts = [p for p in self.posts if p["id"] != post_id]

    def list_categories(self, include_counts: bool = False) -> list[dict[str, Any]]:
        return self.categories

    def create_category(self, name: str, slug: str = "") -> dict[str, Any]:
        if not name.strip():
            raise CMSValidationError("Category name is required.")
        return {"id": "cat-3", "name": name, "slug": cms_db.slugify(slug or name)}

    def update_category(self, category_id: str, name: str, slug: str = "") -> dict[str, Any]:
        return {"id": category_id, "name": name, "slug": cms_db.slugify(slug or name)}

    def delete_category(self, category_id: str) -> None:
        pass

    def list_media(self) -> list[dict[str, Any]]:
        return self.media

    def upload_media(self, *, filename: str, content: bytes, content_type: str | None = None) -> dict[str, Any]:
        if not filename.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")):
            raise CMSValidationError("Unsupported file type.")
        return {
            "id": "med-2",
            "file_name": filename,
            "file_url": f"https://example.supabase.co/storage/v1/object/public/media/{filename}",
            "uploaded_at": "2026-12-12T10:00:00+00:00",
        }

    def delete_media(self, media_id: str) -> None:
        pass


def _make_session() -> AuthSession:
    return AuthSession(
        access_token="fake-jwt-access-token",
        refresh_token="fake-refresh-token",
        user_id="user-123",
        email="admin@pulsecms.dev",
        expires_at=int(time.time()) + 3600,
    )


def _auth_cookies() -> dict[str, str]:
    session = _make_session()
    token = cms_app.serializer.dumps(
        {
            "a": session.access_token,
            "r": session.refresh_token,
            "u": session.user_id,
            "e": session.email,
            "x": session.expires_at,
        }
    )
    return {cms_app.settings.session_cookie_name: token}


def test_slugify_and_sanitize_filename() -> None:
    assert cms_db.slugify("Hello, World! 2026 — Test") == "hello-world-2026-test"
    assert cms_db.slugify("   ") == "item"
    storage_name, display_name = cms_db.sanitize_filename("../../My Hero Image!.PNG")
    assert display_name == "My-Hero-Image.png"
    assert storage_name.endswith("-My-Hero-Image.png")
    assert ".." not in storage_name


def test_health_endpoint() -> None:
    client = TestClient(cms_app.app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_unauthenticated_redirects_to_login() -> None:
    client = TestClient(cms_app.app, follow_redirects=False)
    for path in ("/", "/posts", "/posts/new", "/categories", "/media"):
        resp = client.get(path)
        assert resp.status_code == 303
        assert resp.headers["location"] == "/login"


def test_login_page_renders() -> None:
    client = TestClient(cms_app.app)
    resp = client.get("/login")
    assert resp.status_code == 200
    assert "Admin Sign In" in resp.text


def test_authenticated_dashboard_pages_and_crud() -> None:
    fake_repo = FakeRepository()
    client = TestClient(cms_app.app, follow_redirects=False)
    cookies = _auth_cookies()

    with patch.object(cms_app, "_resolve_auth", return_value=(_make_session(), fake_repo, False)):
        # Overview
        resp = client.get("/", cookies=cookies)
        assert resp.status_code == 200
        assert "Welcome to PulseCMS" in resp.text
        assert "Published Posts" in resp.text

        # Posts list & filters
        resp = client.get("/posts?q=roadmap&status=draft", cookies=cookies)
        assert resp.status_code == 200
        assert "Draft Roadmap" in resp.text
        assert "Welcome to PulseCMS" not in resp.text

        # New post form & create
        assert client.get("/posts/new", cookies=cookies).status_code == 200
        resp = client.post(
            "/posts/new",
            data={
                "title": "New Launch Post",
                "slug": "new-launch-post",
                "content": "Exciting news!",
                "author": "Admin",
                "status": "published",
                "category": "general",
                "featured_image_url": "",
            },
            cookies=cookies,
        )
        assert resp.status_code == 303
        assert resp.headers["location"] == "/posts"

        # Preview strips <script> via nh3
        resp = client.get("/posts/post-1/preview", cookies=cookies)
        assert resp.status_code == 200
        assert "<strong>bold</strong>" in resp.text
        assert "<script>" not in resp.text

        # Categories CRUD
        assert client.get("/categories", cookies=cookies).status_code == 200
        resp = client.post("/categories", data={"name": "Guides", "slug": ""}, cookies=cookies)
        assert resp.status_code == 303

        # Media page + JSON API + Upload
        assert client.get("/media", cookies=cookies).status_code == 200
        api_list = client.get("/api/media", cookies=cookies)
        assert api_list.status_code == 200
        assert len(api_list.json()["items"]) == 1

        api_upload = client.post(
            "/api/media/upload",
            files={"file": ("banner.png", b"\x89PNG\r\n\x1a\n", "image/png")},
            cookies=cookies,
        )
        assert api_upload.status_code == 201
        assert "banner.png" in api_upload.json()["item"]["file_url"]

        # Reject invalid upload type
        bad_upload = client.post(
            "/api/media/upload",
            files={"file": ("script.exe", b"MZ", "application/octet-stream")},
            cookies=cookies,
        )
        assert bad_upload.status_code == 400


def test_cross_origin_post_blocked() -> None:
    client = TestClient(cms_app.app)
    resp = client.post(
        "/logout",
        headers={"origin": "https://evil.example.com", "host": "127.0.0.1:8000"},
    )
    assert resp.status_code == 403
