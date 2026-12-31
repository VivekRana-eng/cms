"""Automated smoke & unit tests for upgraded F13 CMS (Supabase mocked)."""

from __future__ import annotations

import time
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

import app as cms_app
import db as cms_db
from db import AuthSession, CMSValidationError


class FakeRepository:
    """In-memory fake matching the upgraded CMSRepository API."""

    def __init__(self, client: Any = None, bucket: str | None = None) -> None:
        self.categories = [
            {"id": "c1", "name": "About the Company", "slug": "about", "description": "Story", "section_type": "company", "sort_order": 1, "block_count": 1, "media_count": 1, "post_count": 0},
            {"id": "c2", "name": "Staff", "slug": "staff", "description": "Team", "section_type": "staff", "sort_order": 2, "block_count": 0, "media_count": 0, "post_count": 0},
            {"id": "c3", "name": "Projects", "slug": "projects", "description": "Portfolio", "section_type": "projects", "sort_order": 3, "block_count": 0, "media_count": 0, "post_count": 0},
            {"id": "c4", "name": "Services", "slug": "services", "description": "Offerings", "section_type": "services", "sort_order": 4, "block_count": 0, "media_count": 0, "post_count": 0},
            {"id": "c5", "name": "Contact", "slug": "contact", "description": "Reach us", "section_type": "contact", "sort_order": 5, "block_count": 0, "media_count": 0, "post_count": 0},
        ]
        self.pages = [
            {
                "id": "pg-1",
                "title": "APS Showcase",
                "slug": "aps-showcase",
                "description": "Dynamic sample page",
                "category": "projects",
                "status": "published",
                "seo_title": "",
                "seo_description": "",
                "sort_order": 1,
                "block_count": 1,
                "created_at": "2026-12-28T10:00:00+00:00",
                "updated_at": "2026-12-29T10:00:00+00:00",
            }
        ]
        self.blocks = [
            {
                "id": "blk-1",
                "page_id": "pg-1",
                "category": "about",
                "block_type": "text",
                "title": "Our Mission",
                "subtitle": "Since 2020",
                "content": "Building **modern** solutions.\n\n<script>alert(1)</script>",
                "media_url": None,
                "thumbnail_url": None,
                "metadata": {"badge": "Core"},
                "sort_order": 1,
                "status": "published",
                "updated_at": "2026-12-29T10:00:00+00:00",
            },
            {
                "id": "blk-2",
                "page_id": "pg-1",
                "category": "about",
                "block_type": "video",
                "title": "Company Intro",
                "subtitle": "2 min overview",
                "content": "",
                "media_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "thumbnail_url": None,
                "metadata": {},
                "sort_order": 2,
                "status": "published",
                "updated_at": "2026-12-29T10:05:00+00:00",
            },
        ]
        self.posts = [
            {
                "id": "post-1",
                "title": "Welcome Post",
                "slug": "welcome-post",
                "content": "# Hello\n\nThis is **bold**.\n\n<script>alert(1)</script>",
                "author": "Admin",
                "status": "published",
                "category": "about",
                "featured_image_url": "https://example.supabase.co/storage/v1/object/public/media/hero.png",
                "created_at": "2026-12-01T10:00:00+00:00",
                "updated_at": "2026-12-10T12:30:00+00:00",
            }
        ]
        self.media = [
            {
                "id": "med-1",
                "file_name": "hero.png",
                "file_url": "https://example.supabase.co/storage/v1/object/public/media/hero.png",
                "media_type": "image",
                "category": "about",
                "alt_text": "Hero",
                "caption": "",
                "is_external": False,
                "uploaded_at": "2026-12-01T10:00:00+00:00",
            },
            {
                "id": "med-2",
                "file_name": "intro-video",
                "file_url": "https://youtu.be/dQw4w9WgXcQ",
                "media_type": "video",
                "category": "about",
                "alt_text": "",
                "caption": "YouTube demo",
                "is_external": True,
                "uploaded_at": "2026-12-02T10:00:00+00:00",
            },
        ]

    def get_overview(self, recent_limit: int = 6) -> dict[str, Any]:
        return {
            "schema_upgrade_needed": False,
            "metrics": {
                "total_pages": len(self.pages),
                "published_pages": 1,
                "total_blocks": len(self.blocks),
                "text_blocks": 1,
                "images_count": 1,
                "videos_count": 2,
                "total_categories": len(self.categories),
                "total_posts": len(self.posts),
                "published_posts": 1,
                "draft_posts": 0,
                "published_ratio": 100,
            },
            "categories": self.categories,
            "recent_pages": self.pages,
            "recent_posts": self.posts,
            "recent_media": self.media,
            "categories_map": {c["slug"]: c["name"] for c in self.categories},
        }

    def list_categories(self, include_counts: bool = False) -> list[dict[str, Any]]:
        return self.categories

    def get_category_by_slug(self, slug: str) -> dict[str, Any] | None:
        return next((c for c in self.categories if c["slug"] == slug), None)

    def create_category(self, **kwargs: Any) -> dict[str, Any]:
        return {"id": "c-new", **kwargs}

    def update_category(self, category_id: str, **kwargs: Any) -> dict[str, Any]:
        return {"id": category_id, **kwargs}

    def delete_category(self, category_id: str) -> None:
        pass

    def list_pages(self, **kwargs: Any) -> list[dict[str, Any]]:
        return self.pages

    def get_page(self, page_id: str) -> dict[str, Any] | None:
        return next((p for p in self.pages if p["id"] == page_id), None)

    def get_page_by_slug(self, slug: str) -> dict[str, Any] | None:
        return next((p for p in self.pages if p["slug"] == slug), None)

    def create_page(self, **kwargs: Any) -> dict[str, Any]:
        if not kwargs.get("title"):
            raise CMSValidationError("Page title is required.")
        return {"id": "pg-new", **kwargs}

    def update_page(self, page_id: str, **kwargs: Any) -> dict[str, Any]:
        return {"id": page_id, **kwargs}

    def delete_page(self, page_id: str) -> None:
        pass

    def list_blocks(self, *, page_id=None, category=None, block_type="", block_types=None, status="", search="") -> list[dict[str, Any]]:
        rows = self.blocks
        if page_id:
            rows = [b for b in rows if b.get("page_id") == page_id]
        if category:
            rows = [b for b in rows if b.get("category") == category]
        if block_type:
            rows = [b for b in rows if b.get("block_type") == block_type]
        if block_types:
            rows = [b for b in rows if b.get("block_type") in block_types]
        if status:
            rows = [b for b in rows if b.get("status") == status]
        if search:
            q = search.lower()
            rows = [b for b in rows if q in (b.get("title") or "").lower()]
        return rows

    def create_block(self, **kwargs: Any) -> dict[str, Any]:
        if kwargs.get("block_type") in {"image", "video"} and not kwargs.get("media_url"):
            raise CMSValidationError("Media URL required.")
        return {"id": "blk-new", **kwargs}

    def update_block(self, block_id: str, **kwargs: Any) -> dict[str, Any]:
        return {"id": block_id, **kwargs}

    def move_block(self, block_id: str, direction: str, **kwargs: Any) -> None:
        pass

    def toggle_block_status(self, block_id: str) -> dict[str, Any]:
        return {"id": block_id, "status": "draft"}

    def delete_block(self, block_id: str) -> None:
        pass

    def list_posts(self, search="", status="", category="") -> list[dict[str, Any]]:
        return self.posts

    def get_post(self, post_id: str) -> dict[str, Any] | None:
        return next((p for p in self.posts if p["id"] == post_id), None)

    def create_post(self, **kwargs: Any) -> dict[str, Any]:
        return {"id": "post-2", **kwargs}

    def update_post(self, post_id: str, **kwargs: Any) -> dict[str, Any]:
        return {"id": post_id, **kwargs}

    def delete_post(self, post_id: str) -> None:
        pass

    def list_media(self, *, media_type="", category="", search="") -> list[dict[str, Any]]:
        rows = self.media
        if media_type:
            rows = [m for m in rows if m.get("media_type") == media_type]
        if category:
            rows = [m for m in rows if m.get("category") == category]
        return rows

    def upload_media(self, *, filename: str, content: bytes, content_type=None, **kwargs) -> dict[str, Any]:
        if not filename.endswith((".png", ".jpg", ".mp4", ".webm", ".pdf")):
            raise CMSValidationError("Unsupported file type.")
        return {
            "id": "med-new",
            "file_name": filename,
            "file_url": f"https://example.supabase.co/storage/v1/object/public/media/{filename}",
            "media_type": cms_db.detect_media_type(filename, content_type),
        }

    def add_external_media(self, **kwargs: Any) -> dict[str, Any]:
        return {"id": "med-ext", **kwargs}

    def delete_media(self, media_id: str) -> None:
        pass


def _make_session() -> AuthSession:
    return AuthSession(
        access_token="fake-jwt-access-token",
        refresh_token="fake-refresh-token",
        user_id="user-123",
        email="admin@f13cms.dev",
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


def test_helpers_slug_media_and_video_embeds() -> None:
    assert cms_db.slugify("About the Company — APS!") == "about-the-company-aps"
    assert cms_db.detect_media_type("promo.mp4") == "video"
    assert cms_db.detect_media_type("photo.webp") == "image"
    assert cms_db.detect_media_type("brochure.pdf") == "document"
    assert cms_db.detect_media_type("https://youtu.be/abc123") == "video"
    assert cms_db.get_video_embed_url("https://www.youtube.com/watch?v=abc123") == "https://www.youtube.com/embed/abc123"
    assert cms_db.get_video_embed_url("https://youtu.be/xyz789") == "https://www.youtube.com/embed/xyz789"
    assert cms_db.get_video_embed_url("https://vimeo.com/12345678") == "https://player.vimeo.com/video/12345678"
    assert cms_db.get_video_embed_url("https://cdn.example.com/clip.mp4") is None


def test_unauthenticated_redirects_to_login() -> None:
    client = TestClient(cms_app.app, follow_redirects=False)
    for path in ("/", "/pages", "/sections/about", "/text-blocks", "/posts", "/categories", "/media"):
        resp = client.get(path)
        assert resp.status_code == 303
        assert resp.headers["location"] == "/login"


def test_upgraded_dashboard_pages_sections_blocks_and_media() -> None:
    fake_repo = FakeRepository()
    client = TestClient(cms_app.app, follow_redirects=False)
    client.cookies.update(_auth_cookies())

    with patch.object(cms_app, "_resolve_auth", return_value=(_make_session(), fake_repo, False)):
        # Overview shows all 5 website sections + KPIs
        r = client.get("/")
        assert r.status_code == 200
        for label in ("About the Company", "Staff", "Projects", "Services", "Contact", "Videos", "Images"):
            assert label in r.text

        # Section workspace (with XSS stripped & YouTube embed rendered)
        r = client.get("/sections/about")
        assert r.status_code == 200
        assert "Our Mission" in r.text
        assert "<script>" not in r.text
        assert "youtube.com/embed/dQw4w9WgXcQ" in r.text

        # Dynamic Pages CRUD & Builder & Preview
        assert client.get("/pages").status_code == 200
        assert client.get("/pages/new").status_code == 200
        r = client.post("/pages/new", data={"title": "Careers", "slug": "", "status": "draft"})
        assert r.status_code == 303
        assert r.headers["location"] == "/pages/pg-new"
        assert client.get("/pages/pg-1").status_code == 200
        r = client.get("/pages/pg-1/preview")
        assert r.status_code == 200
        assert "Our Mission" in r.text
        assert "youtube.com/embed/dQw4w9WgXcQ" in r.text
        assert "<script>" not in r.text

        # Content Blocks create/move/toggle/delete
        r = client.post("/blocks/new", data={"category": "staff", "block_type": "card", "title": "Alex", "subtitle": "CEO"})
        assert r.status_code == 303
        assert r.headers["location"] == "/sections/staff"
        assert client.post("/blocks/blk-1/toggle", data={"next_url": "/sections/about"}).status_code == 303
        assert client.post("/blocks/blk-1/move", data={"direction": "down", "scope_category": "about"}).status_code == 303

        # Text library
        r = client.get("/text-blocks")
        assert r.status_code == 200
        assert "Our Mission" in r.text

        # Media tabs + video external link + upload
        assert client.get("/media?type=image").status_code == 200
        assert client.get("/media?type=video").status_code == 200
        r = client.post("/media/external", data={"file_name": "Demo", "file_url": "https://youtu.be/xyz789", "media_type": "video"})
        assert r.status_code == 303
        r = client.post("/api/media/upload", files={"file": ("clip.mp4", b"fake-mp4", "video/mp4")})
        assert r.status_code == 201
        assert r.json()["item"]["media_type"] == "video"


def test_public_headless_json_api() -> None:
    fake_repo = FakeRepository()
    client = TestClient(cms_app.app)
    with patch.object(cms_app, "_public_repo", return_value=fake_repo):
        r1 = client.get("/api/public/overview")
        assert r1.status_code == 200
        assert r1.headers.get("access-control-allow-origin") == "*"
        assert len(r1.json()["categories"]) == 5

        r2 = client.get("/api/public/sections/about")
        assert r2.status_code == 200
        assert len(r2.json()["blocks"]) == 2

        r3 = client.get("/api/public/pages/aps-showcase")
        assert r3.status_code == 200
        assert r3.json()["page"]["slug"] == "aps-showcase"

        r4 = client.get("/api/public/media?type=video")
        assert r4.status_code == 200
        assert len(r4.json()["items"]) == 1


def test_rbac_admin_hr_staff_and_approvals() -> None:
    fake_repo = FakeRepository()
    # Add RBAC methods dynamically for test isolation
    users_store = [
        {"id": "u1", "email": "admin@f13cms.dev", "full_name": "Main Admin", "role": "admin", "permissions": cms_db.normalize_permissions("admin")},
        {"id": "u2", "email": "hr@f13cms.dev", "full_name": "HR Lead", "role": "hr", "permissions": cms_db.normalize_permissions("hr")},
        {"id": "u3", "email": "testing@example.com", "full_name": "Tester", "role": "editor", "permissions": cms_db.normalize_permissions("editor")},
    ]

    def get_user_access(email: str):
        row = next((u for u in users_store if u["email"] == email.lower()), None)
        if row:
            return row["role"], dict(row["permissions"]), True
        return "editor", cms_db.normalize_permissions("editor"), True

    fake_repo.get_user_access = get_user_access  # type: ignore[attr-defined]
    fake_repo.list_users = lambda: users_store  # type: ignore[attr-defined]
    fake_repo.list_pending_approvals = lambda: {  # type: ignore[attr-defined]
        "posts": [{"id": "p-draft", "title": "Tester Draft", "slug": "tester-draft", "author": "Tester", "category": "about", "updated_at": "2026-12-30T10:00:00+00:00"}],
        "pages": [],
        "blocks": [],
    }
    fake_repo.approve_item = lambda kind, item_id: None  # type: ignore[attr-defined]
    fake_repo.create_cms_user = lambda **kw: ({"id": "u-new", **kw}, False)  # type: ignore[attr-defined]
    fake_repo.update_user_role = lambda rid, role, permissions=None: {"id": rid, "email": "testing@example.com", "role": role, "permissions": permissions}  # type: ignore[attr-defined]

    def _session_for(email: str) -> AuthSession:
        return AuthSession(
            access_token="tok",
            refresh_token="ref",
            user_id="uid",
            email=email,
            expires_at=int(time.time()) + 3600,
        )

    client = TestClient(cms_app.app, follow_redirects=False)
    client.cookies.update(_auth_cookies())

    # 1. Admin sees Pending Approvals & Team/Staff and can approve drafts
    with patch.object(cms_app, "_resolve_auth", return_value=(_session_for("admin@f13cms.dev"), fake_repo, False)):
        r = client.get("/approvals")
        assert r.status_code == 200
        assert "Tester Draft" in r.text
        assert client.post("/approvals/post/p-draft/approve").status_code == 303

        r_users = client.get("/users")
        assert r_users.status_code == 200
        assert "Team &amp; Permissions Directory" in r_users.text
        assert "Data Remove" in r_users.text

    onboarding_store: list[dict] = []
    fake_repo.list_onboarding_candidates = lambda: list(onboarding_store)  # type: ignore[attr-defined]
    fake_repo.get_onboarding_candidate = lambda cid: next((x for x in onboarding_store if x["id"] == cid), None)  # type: ignore[attr-defined]
    fake_repo.upload_onboarding_document = lambda **kw: (kw["filename"], "https://example.com/" + kw["filename"])  # type: ignore[attr-defined]
    fake_repo.create_onboarding_candidate = lambda **kw: (onboarding_store.append({"id": "c1", "admin_feedback": "", **kw}) or onboarding_store[-1])  # type: ignore[attr-defined]
    fake_repo.sync_onboarding_portal_state = lambda cid, **kw: (onboarding_store[0].update({k: v for k, v in kw.items() if v is not None}) or onboarding_store[0])  # type: ignore[attr-defined]
    fake_repo.reject_onboarding_candidate = lambda cid, **kw: (onboarding_store[0].update({"status": "rejected", "admin_feedback": kw["feedback"]}) or onboarding_store[0])  # type: ignore[attr-defined]
    fake_repo.resubmit_onboarding_candidate = lambda cid, **kw: (onboarding_store[0].update({"status": "pending_admin", "doc_notes": kw.get("doc_notes", "")}) or onboarding_store[0])  # type: ignore[attr-defined]
    fake_repo.approve_onboarding_candidate = lambda cid, **kw: (onboarding_store[0].update({"status": "processing", "admin_feedback": ""}) or onboarding_store[0])  # type: ignore[attr-defined]
    fake_repo.mark_onboarding_active = lambda cid, **kw: (onboarding_store[0].update({"status": "active", **kw}) or onboarding_store[0])  # type: ignore[attr-defined]
    fake_repo.delete_onboarding_candidate = lambda cid: None  # type: ignore[attr-defined]

    # 2. HR submits intern onboarding with edited sending copy -> directly 'processing' with portal link
    with patch.object(cms_app, "_resolve_auth", return_value=(_session_for("hr@f13cms.dev"), fake_repo, False)):
        r_hr_users = client.get("/users")
        assert r_hr_users.status_code == 200
        assert "Onboarding" in r_hr_users.text
        r_onboard = client.get("/onboarding")
        assert r_onboard.status_code == 200
        assert "New Intern Onboarding Kit" in r_onboard.text
        assert "Terms of Internship" in r_onboard.text
        assert '<h2 class="card-title">Pending Admin Approval</h2>' not in r_onboard.text
        assert '<h2 class="card-title">Processing (Sent to Intern)</h2>' not in r_onboard.text
        r_create_ob = client.post(
            "/onboarding",
            data={
                "full_name": "Rahul Sharma",
                "email": "rahul@example.com",
                "doc_notes": "Stipend 10k",
                "doc_select_offer_letter": "1",
                "doc_body_offer_letter": "CUSTOM OFFER FOR RAHUL ONLY",
                "doc_select_terms": "1",
                "include_poster": "1",
            },
        )
        assert r_create_ob.status_code == 303
        assert onboarding_store[0]["status"] == "processing"
        portal_token = onboarding_store[0]["documents_json"]["portal_token"]
        assert portal_token
        r_onboard_proc = client.get("/onboarding")
        assert "Processing (Sent to Intern)" in r_onboard_proc.text
        assert "data-edit-active-profile" in r_onboard_proc.text
        assert "data-view-active-profile" in r_onboard_proc.text
        doc_items = onboarding_store[0]["documents_json"]["items"]
        assert doc_items["offer_letter"]["edited"] is True
        assert "CUSTOM OFFER FOR RAHUL ONLY" in doc_items["offer_letter"]["body"]
        assert doc_items["terms"]["edited"] is False
        # Master template remains untouched
        import onboarding_docs as od
        assert "CUSTOM OFFER FOR RAHUL ONLY" not in od.ONBOARDING_DOC_MAP["offer_letter"]["default_body"]
        # Printable sending-copy view works
        r_doc_view = client.get("/onboarding/c1/doc/offer_letter")
        assert r_doc_view.status_code == 200
        assert "CUSTOM OFFER FOR RAHUL ONLY" in r_doc_view.text

    # 2b. Public self-service intern portal (no login required)
    import onboarding_portal as op
    try:
        r_portal = client.get(f"/onboarding/portal/{portal_token}")
        assert r_portal.status_code == 200
        assert "Review &amp; Sign Onboarding Documents" in r_portal.text
        assert "CUSTOM OFFER FOR RAHUL ONLY" not in r_portal.text
        assert "Send to HR" in r_portal.text

        # View document via portal link
        r_pdoc = client.get(f"/onboarding/portal/{portal_token}/doc/offer_letter")
        assert r_pdoc.status_code == 200
        assert "CUSTOM OFFER FOR RAHUL ONLY" in r_pdoc.text

        # Submit blocked before docs are signed
        r_sub_early = client.post(
            f"/onboarding/portal/{portal_token}/submit",
            json={
                "full_name": "Rahul Sharma",
                "email": "rahul@example.com",
                "phone": "9999999999",
                "emergency_phone": "8888888888",
                "address": "New Delhi",
            },
        )
        assert r_sub_early.status_code == 400

        # Signing blocked until all mandatory documents are uploaded
        r_s_blocked = client.post(
            f"/onboarding/portal/{portal_token}/sign/offer_letter",
            json={"signed_name": "Rahul Sharma", "consent": True},
        )
        assert r_s_blocked.status_code == 400

        # Upload all mandatory documents first
        for ut in op.MANDATORY_UPLOAD_TYPES:
            r_up = client.post(
                f"/onboarding/portal/{portal_token}/upload",
                data={"doc_type": ut},
                files={"file": ("doc.pdf", b"%PDF-1.4 fake", "application/pdf")},
            )
            assert r_up.status_code == 200
            assert r_up.json()["ok"] is True

        # Sign offer_letter only -> still blocked from submit
        r_s1 = client.post(
            f"/onboarding/portal/{portal_token}/sign/offer_letter",
            json={"signed_name": "Rahul Sharma", "consent": True},
        )
        assert r_s1.status_code == 200
        assert r_s1.json()["progress"]["signed_count"] == 1
        assert r_s1.json()["progress"]["all_signed"] is False

        # Sign terms -> all signed
        r_s2 = client.post(
            f"/onboarding/portal/{portal_token}/sign/terms",
            json={"signed_name": "Rahul Sharma", "consent": True},
        )
        assert r_s2.status_code == 200
        assert r_s2.json()["progress"]["all_signed"] is True

        # Submit blocked when required details are missing
        r_sub_missing = client.post(
            f"/onboarding/portal/{portal_token}/submit",
            json={"full_name": "Rahul Sharma", "email": "rahul@example.com"},
        )
        assert r_sub_missing.status_code == 400

        # Submit succeeds once all docs signed + all details filled
        r_sub_ok = client.post(
            f"/onboarding/portal/{portal_token}/submit",
            json={
                "full_name": "Rahul Sharma",
                "email": "rahul@example.com",
                "phone": "9999999999",
                "emergency_phone": "8888888888",
                "emergency_name": "Father",
                "address": "47, Kapashera, New Delhi",
            },
        )
        assert r_sub_ok.status_code == 200
        assert r_sub_ok.json()["ok"] is True

        # HR loads /onboarding -> portal updates auto-sync and intern appears in Pending HR Verification (not Active yet)
        with patch.object(cms_app, "_resolve_auth", return_value=(_session_for("hr@f13cms.dev"), fake_repo, False)):
            r_hr_after = client.get("/onboarding")
            assert r_hr_after.status_code == 200
            assert onboarding_store[0]["status"] == "processing"
            assert "Pending HR Verification" in r_hr_after.text
            assert "Emergency Phone: 8888888888" in onboarding_store[0]["intern_info"]
            assert "47, Kapashera, New Delhi" in onboarding_store[0]["intern_info"]
            assert "Aadhaar / UIDAI Card" in r_hr_after.text

            # HR verifies & activates intern -> moves to Active Interns
            r_verify = client.post("/onboarding/c1/verify-activate")
            assert r_verify.status_code == 303
            assert onboarding_store[0]["status"] == "active"
    finally:
        # Clean up test artifacts from local portal state/uploads
        st = op.load_portal_state(portal_token)
        if st:
            for uf in (st.get("documents_json") or {}).get("uploaded_docs", []):
                op.delete_portal_upload_file(uf.get("stored_name", ""))
        op.delete_portal_state(portal_token)

    with patch.object(cms_app, "_resolve_auth", return_value=(_session_for("hr@f13cms.dev"), fake_repo, False)):
        r_add = client.post(
            "/users",
            data={"full_name": "New Staff", "email": "staff@f13.tech", "role": "editor", "password": "StrongPassword1!", "can_add": "1", "can_edit": "1"},
        )
        assert r_add.status_code == 303
        assert r_add.headers["location"] == "/users"
        # Blocked from escalating to Admin
        r_esc = client.post("/users", data={"email": "x@f13.tech", "role": "admin"})
        assert r_esc.status_code == 303
        # Blocked from /approvals
        r_app = client.get("/approvals")
        assert r_app.status_code == 303

    # 3. Testing/Editor is draft-only: cannot publish, delete, or open /users
    with patch.object(cms_app, "_resolve_auth", return_value=(_session_for("testing@example.com"), fake_repo, False)):
        r_post_form = client.get("/posts/new")
        assert r_post_form.status_code == 200
        assert "Draft Only" in r_post_form.text

        # Trying to force status=published still saves as draft
        captured = {}
        orig_create = fake_repo.create_post
        def spy_create(**kw):
            captured.update(kw)
            return orig_create(**kw)
        fake_repo.create_post = spy_create  # type: ignore[method-assign]
        r_pub = client.post("/posts/new", data={"title": "Test", "status": "published", "content": "hi"})
        assert r_pub.status_code == 303
        assert captured["status"] == "draft"

        assert client.get("/users").status_code == 303
        assert client.post("/posts/post-1/delete").status_code == 303
