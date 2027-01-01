"""F13CMS — Dynamic Modular CMS Dashboard (FastAPI + Jinja2 + Supabase)."""

from __future__ import annotations

import html
import ipaddress
import json
import mimetypes
import re
import smtplib
import time
import uuid
import httpx
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlparse

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, SignatureExpired, URLSafeSerializer, URLSafeTimedSerializer

from config import settings
from gmail_service import build_gmail_compose_url
from onboarding_docs import (
    JOINING_POSTER_URL,
    ONBOARDING_DOC_TEMPLATES,
    build_onboarding_doc_pdf,
    build_sending_documents,
    get_master_templates_for_ui,
    upgrade_legacy_doc_body,
)
from onboarding_portal import (
    ALLOWED_PORTAL_UPLOAD_EXTS,
    MAX_PORTAL_UPLOAD_BYTES,
    REQUIRED_UPLOAD_TYPES,
    delete_portal_upload_file,
    format_intern_info_from_submission,
    generate_portal_token,
    get_portal_progress,
    get_portal_upload_path,
    load_portal_state,
    save_portal_state,
    save_portal_upload_file,
    validate_submission_details,
)
from offboarding_certificate import (
    build_completion_certificate,
    generate_unique_certificate_id,
    render_certificate_preview_png,
)
from offboarding_docs import EXIT_CHECKLIST_ITEMS, OFFBOARDING_DOC_TEMPLATES
from offboarding_portal import (
    build_offboarding_gmail_compose_url,
    create_or_get_offboarding_portal,
    find_offboarding_portal,
    get_offboarding_portal_progress,
    list_all_offboarding_portals,
    load_offboarding_certificate_pdf,
    load_offboarding_portal_state,
    refresh_offboarding_docs_with_details,
    save_offboarding_certificate_pdf,
    save_offboarding_portal_state,
    send_offboarding_signing_email,
)
from db import (
    PERMISSION_KEYS,
    PERMISSION_LABELS,
    SECTION_LABELS,
    AuthSession,
    CMSAuthError,
    CMSDatabaseError,
    CMSRepository,
    CMSSchemaUpgradeNeeded,
    CMSValidationError,
    filter_blocks_list,
    filter_media_list,
    get_authenticated_client,
    get_base_client,
    get_video_embed_url,
    get_youtube_thumbnail,
    normalize_permissions,
    refresh_admin_session,
    sign_in_admin,
    sign_out_admin,
)

try:
    import markdown as md_lib
except ImportError:  # pragma: no cover
    md_lib = None

try:
    import nh3
except ImportError:  # pragma: no cover
    nh3 = None

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

SESSION_MAX_AGE_SECONDS = 60 * 60 * 24 * 7  # 7 days
FLASH_COOKIE_NAME = "f13cms_flash"

serializer = URLSafeTimedSerializer(settings.session_secret, salt="f13cms-session-v1")

app = FastAPI(title=settings.app_name, docs_url="/api/docs", redoc_url=None)
app.add_middleware(GZipMiddleware, minimum_size=500)


@app.middleware("http")
async def add_cache_headers(request: Request, call_next: Any) -> Response:
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "public, max-age=86400")
    elif request.url.path.startswith("/api/public/"):
        response.headers.setdefault(
            "Cache-Control", "public, max-age=30, stale-while-revalidate=60"
        )
    return response


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


# ----------------------------------------------------------------------------
# Template Filters
# ----------------------------------------------------------------------------
def format_datetime(value: str | None, fmt: str = "%b %d, %Y · %H:%M") -> str:
    if not value:
        return "—"
    try:
        cleaned = str(value).replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        return dt.strftime(fmt)
    except ValueError:
        return str(value)


def format_date_short(value: str | None) -> str:
    return format_datetime(value, fmt="%b %d, %Y")


def render_markdown_safe(source: str | None) -> str:
    """Render Markdown to sanitized HTML to prevent XSS."""
    text = source or ""
    if not text.strip():
        return "<p class='empty-preview'>No content written yet.</p>"
    if md_lib is not None:
        raw_html = md_lib.markdown(
            text,
            extensions=["extra", "fenced_code", "tables", "sane_lists", "nl2br"],
        )
    else:
        raw_html = f"<pre>{html.escape(text)}</pre>"

    if nh3 is not None:
        allowed_tags = {
            "a", "abbr", "b", "blockquote", "br", "code", "del", "em",
            "h1", "h2", "h3", "h4", "h5", "h6", "hr", "i", "img", "li",
            "ol", "p", "pre", "s", "strong", "table", "tbody", "td", "th",
            "thead", "tr", "ul",
        }
        allowed_attrs = {
            "a": {"href", "title", "target"},
            "img": {"src", "alt", "title"},
            "code": {"class"},
            "th": {"align"},
            "td": {"align"},
        }
        return nh3.clean(
            raw_html,
            tags=allowed_tags,
            attributes=allowed_attrs,
            url_schemes={"http", "https", "mailto"},
            link_rel="noopener noreferrer",
        )
    return html.escape(raw_html)


templates.env.filters["datetime"] = format_datetime
templates.env.filters["date_short"] = format_date_short
templates.env.filters["markdown_safe"] = render_markdown_safe
templates.env.filters["video_embed"] = get_video_embed_url
templates.env.filters["yt_thumb"] = get_youtube_thumbnail


# ----------------------------------------------------------------------------
# Session, Flash & Security Helpers
# ----------------------------------------------------------------------------
def _set_session_cookie(response: Response, session: AuthSession) -> None:
    payload = {
        "a": session.access_token,
        "r": session.refresh_token,
        "u": session.user_id,
        "e": session.email,
        "x": session.expires_at,
    }
    token = serializer.dumps(payload)
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=SESSION_MAX_AGE_SECONDS,
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=settings.session_cookie_name, path="/")


def _set_flash(response: Response, message: str, category: str = "success") -> None:
    data = json.dumps({"message": message, "category": category})
    response.set_cookie(
        key=FLASH_COOKIE_NAME,
        value=quote(data),
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=30,
        path="/",
    )


def _pop_flash(request: Request) -> tuple[dict[str, str] | None, bool]:
    raw = request.cookies.get(FLASH_COOKIE_NAME)
    if not raw:
        return None, False
    try:
        parsed = json.loads(unquote(raw))
        if isinstance(parsed, dict) and parsed.get("message"):
            return {
                "message": str(parsed["message"]),
                "category": str(parsed.get("category", "info")),
            }, True
    except (ValueError, TypeError):
        pass
    return None, True


def _clear_flash_cookie(response: Response) -> None:
    response.delete_cookie(key=FLASH_COOKIE_NAME, path="/")


def _read_session(request: Request) -> AuthSession | None:
    raw = request.cookies.get(settings.session_cookie_name)
    if not raw:
        return None
    try:
        payload = serializer.loads(raw, max_age=SESSION_MAX_AGE_SECONDS)
    except (BadSignature, SignatureExpired):
        return None
    access_token = payload.get("a")
    if not access_token:
        return None
    return AuthSession(
        access_token=str(access_token),
        refresh_token=str(payload.get("r") or ""),
        user_id=str(payload.get("u") or ""),
        email=str(payload.get("e") or ""),
        expires_at=payload.get("x"),
    )


def _redirect_to_login(message: str | None = None, category: str = "info") -> RedirectResponse:
    response = RedirectResponse(url="/login", status_code=303)
    _clear_session_cookie(response)
    if message:
        _set_flash(response, message, category)
    return response


def _require_same_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if not origin:
        return
    origin_host = urlparse(origin).netloc
    request_host = request.headers.get("host", "")
    if origin_host and request_host and origin_host != request_host:
        raise HTTPException(status_code=403, detail="Cross-origin request rejected.")


def _safe_next_url(raw_next: str | None, fallback: str = "/") -> str:
    target = (raw_next or "").strip()
    if target.startswith("/") and not target.startswith("//"):
        return target
    return fallback


def _resolve_auth(request: Request) -> tuple[AuthSession | None, CMSRepository | None, bool]:
    if not settings.is_configured:
        return None, None, False
    session = _read_session(request)
    if not session:
        return None, None, False

    refreshed = False
    now = int(time.time())
    if session.expires_at and now >= int(session.expires_at) - 60:
        if not session.refresh_token:
            return None, None, False
        try:
            session = refresh_admin_session(session.refresh_token)
            refreshed = True
        except CMSAuthError:
            return None, None, False

    client = get_authenticated_client(session.access_token)
    return session, CMSRepository(client), refreshed


def _load_sidebar_categories(repo: CMSRepository | None) -> list[dict[str, Any]]:
    if repo is None:
        return []
    try:
        return repo.list_categories(include_counts=False)
    except Exception:
        return []


def _get_access(
    session: AuthSession | None, repo: CMSRepository | None
) -> tuple[str, dict[str, bool], bool]:
    """Return (role, permissions, roles_table_ready)."""
    if session is None or repo is None:
        return "editor", normalize_permissions("editor"), True
    try:
        if hasattr(repo, "get_user_access"):
            return repo.get_user_access(session.email)
        role, ready = repo.get_user_role(session.email)
        return role, normalize_permissions(role), ready
    except Exception:
        role = (
            "editor"
            if (session.email or "").strip().lower() == "testing@example.com"
            else "admin"
        )
        return role, normalize_permissions(role), False


def _get_role_info(session: AuthSession | None, repo: CMSRepository | None) -> tuple[str, bool, bool]:
    """Return (role, can_publish_or_admin, roles_table_ready)."""
    role, perms, ready = _get_access(session, repo)
    return role, (role == "admin" or bool(perms.get("can_publish"))), ready


def _effective_status(requested_status: str, can_publish: bool) -> str:
    """Users without can_publish can NEVER publish directly — always force 'draft'."""
    if not can_publish:
        return "draft"
    return "published" if (requested_status or "").strip().lower() == "published" else "draft"


async def _parse_form_permissions(request: Request) -> dict[str, bool]:
    """Extract boolean permission checkboxes from a submitted HTML form."""
    form = await request.form()
    return {k: (str(form.get(k, "")).lower() in {"1", "true", "on", "yes"}) for k in PERMISSION_KEYS}


def _render(
    request: Request,
    template_name: str,
    context: dict[str, Any],
    *,
    session: AuthSession | None = None,
    repo: CMSRepository | None = None,
    refreshed: bool = False,
    status_code: int = 200,
    flash_override: dict[str, str] | None = None,
) -> HTMLResponse:
    flash, should_clear_flash = _pop_flash(request)
    if flash_override is not None:
        flash = flash_override

    sidebar_categories = context.get("sidebar_categories")
    if sidebar_categories is None and session is not None and repo is not None:
        sidebar_categories = _load_sidebar_categories(repo)

    user_role, user_perms, roles_table_ready = _get_access(session, repo)
    is_admin = user_role == "admin"
    is_hr = user_role == "hr"
    can_manage_staff = is_admin or is_hr or bool(user_perms.get("can_manage_staff"))
    can_publish = is_admin or bool(user_perms.get("can_publish"))

    base_context = {
        "request": request,
        "app_name": settings.app_name,
        "is_configured": settings.is_configured,
        "has_service_role": settings.has_service_role,
        "storage_bucket": settings.storage_bucket,
        "current_user": (
            {"id": session.user_id, "email": session.email, "role": user_role}
            if session
            else None
        ),
        "user_role": user_role,
        "user_perms": user_perms,
        "is_admin": is_admin,
        "is_hr": is_hr,
        "can_manage_staff": can_manage_staff,
        "can_publish": can_publish,
        "permission_labels": PERMISSION_LABELS,
        "roles_table_ready": roles_table_ready,
        "flash": flash,
        "active_nav": context.get("active_nav", "overview"),
        "sidebar_categories": sidebar_categories or [],
        "categories_map": {
            c["slug"]: c["name"] for c in (sidebar_categories or []) if c.get("slug")
        },
        "schema_upgrade_needed": context.get("schema_upgrade_needed", False),
    }
    base_context.update(context)

    response = templates.TemplateResponse(
        request=request,
        name=template_name,
        context=base_context,
        status_code=status_code,
    )
    if should_clear_flash:
        _clear_flash_cookie(response)
    if refreshed and session is not None:
        _set_session_cookie(response, session)
    return response


def _redirect_with_flash(
    url: str,
    message: str,
    category: str = "success",
    *,
    session: AuthSession | None = None,
    refreshed: bool = False,
) -> RedirectResponse:
    response = RedirectResponse(url=url, status_code=303)
    _set_flash(response, message, category)
    if refreshed and session is not None:
        _set_session_cookie(response, session)
    return response


def _default_author(session: AuthSession) -> str:
    if not session.email:
        return "Admin"
    return session.email.split("@", 1)[0].replace(".", " ").title()


def _parse_metadata(
    *,
    cta_label: str = "",
    cta_url: str = "",
    email: str = "",
    phone: str = "",
    location: str = "",
    badge: str = "",
) -> dict[str, str]:
    meta: dict[str, str] = {}
    if cta_label.strip():
        meta["cta_label"] = cta_label.strip()
    if cta_url.strip():
        meta["cta_url"] = cta_url.strip()
    if email.strip():
        meta["email"] = email.strip()
    if phone.strip():
        meta["phone"] = phone.strip()
    if location.strip():
        meta["location"] = location.strip()
    if badge.strip():
        meta["badge"] = badge.strip()
    return meta


def _public_cors_json(payload: dict[str, Any], status_code: int = 200) -> JSONResponse:
    resp = JSONResponse(payload, status_code=status_code)
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
    return resp


def _public_repo() -> CMSRepository:
    return CMSRepository(get_base_client())


# ----------------------------------------------------------------------------
# Health Check
# ----------------------------------------------------------------------------
@app.get("/health")
async def health() -> JSONResponse:
    return JSONResponse(
        {
            "status": "ok",
            "app": settings.app_name,
            "supabase_configured": settings.is_configured,
            "storage_bucket": settings.storage_bucket,
        }
    )


# ----------------------------------------------------------------------------
# Authentication Routes
# ----------------------------------------------------------------------------
@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request) -> Response:
    session, _, refreshed = _resolve_auth(request)
    if session is not None:
        response = RedirectResponse(url="/", status_code=303)
        if refreshed:
            _set_session_cookie(response, session)
        return response
    return _render(
        request,
        "login.html",
        {"page_title": "Sign In", "email": ""},
    )


@app.post("/login", response_class=HTMLResponse)
async def login_submit(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
) -> Response:
    _require_same_origin(request)
    if not settings.is_configured:
        return _render(
            request,
            "login.html",
            {
                "page_title": "Sign In",
                "email": email,
                "error": "Supabase is not configured yet. Add SUPABASE_URL and SUPABASE_KEY to .env or Vercel Environment Variables.",
            },
            status_code=503,
        )
    try:
        session = sign_in_admin(email, password)
    except (CMSAuthError, CMSDatabaseError) as exc:
        return _render(
            request,
            "login.html",
            {"page_title": "Sign In", "email": email, "error": str(exc)},
            status_code=401,
        )

    response = RedirectResponse(url="/", status_code=303)
    _set_session_cookie(response, session)
    _set_flash(response, f"Welcome back, {session.email}.", "success")
    return response


@app.post("/logout")
async def logout(request: Request) -> RedirectResponse:
    _require_same_origin(request)
    session = _read_session(request)
    if session:
        sign_out_admin(session.access_token)
    return _redirect_to_login("You have been signed out.", "info")


# ----------------------------------------------------------------------------
# Overview Dashboard
# ----------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
async def overview(request: Request) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    error: str | None = None
    data: dict[str, Any] = {
        "schema_upgrade_needed": False,
        "metrics": {
            "total_pages": 0,
            "published_pages": 0,
            "total_blocks": 0,
            "text_blocks": 0,
            "images_count": 0,
            "videos_count": 0,
            "total_categories": 0,
            "total_posts": 0,
            "published_posts": 0,
            "draft_posts": 0,
            "published_ratio": 0,
        },
        "categories": [],
        "recent_pages": [],
        "recent_posts": [],
        "recent_media": [],
        "categories_map": {},
    }
    try:
        data = repo.get_overview(recent_limit=6)
    except CMSDatabaseError as exc:
        error = str(exc)

    return _render(
        request,
        "overview.html",
        {
            "page_title": "Overview",
            "active_nav": "overview",
            "schema_upgrade_needed": data["schema_upgrade_needed"],
            "sidebar_categories": data["categories"],
            "metrics": data["metrics"],
            "categories": data["categories"],
            "recent_pages": data["recent_pages"],
            "recent_posts": data["recent_posts"],
            "recent_media": data["recent_media"],
            "categories_map": data["categories_map"],
            "error": error,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


# ----------------------------------------------------------------------------
# Dynamic Website Sections (About, Staff, Projects, Services, Contact, ...)
# ----------------------------------------------------------------------------
@app.get("/sections/{category_slug}", response_class=HTMLResponse)
async def section_workspace(
    request: Request,
    category_slug: str,
    type: str = "",
    q: str = "",
) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    categories: list[dict[str, Any]] = []
    category_obj: dict[str, Any] | None = None
    blocks: list[dict[str, Any]] = []
    all_blocks: list[dict[str, Any]] = []
    schema_upgrade_needed = False
    error: str | None = None

    try:
        # Single fast cached categories fetch + single blocks fetch (eliminated 5 redundant calls!)
        categories = repo.list_categories(include_counts=False)
        category_obj = next((c for c in categories if c.get("slug") == category_slug), None)
        if not category_obj:
            return _redirect_with_flash(
                "/categories",
                f'Category "{category_slug}" not found.',
                "error",
                session=session,
                refreshed=refreshed,
            )
        try:
            all_blocks = repo.list_blocks(category=category_slug)
            blocks = filter_blocks_list(all_blocks, block_type=type, search=q)
        except CMSSchemaUpgradeNeeded as exc:
            schema_upgrade_needed = True
            error = str(exc)
    except CMSDatabaseError as exc:
        error = str(exc)

    sec_type = (category_obj or {}).get("section_type", "general")
    labels = SECTION_LABELS.get(sec_type, SECTION_LABELS["general"])

    counts = {
        "all": len(all_blocks),
        "text": sum(1 for b in all_blocks if b.get("block_type") in {"text", "heading", "contact_info", "button"}),
        "image": sum(1 for b in all_blocks if b.get("block_type") == "image"),
        "video": sum(1 for b in all_blocks if b.get("block_type") == "video"),
        "card": sum(1 for b in all_blocks if b.get("block_type") == "card"),
    }

    return _render(
        request,
        "section.html",
        {
            "page_title": (category_obj or {}).get("name", category_slug),
            "active_nav": f"section:{category_slug}",
            "sidebar_categories": categories,
            "categories": categories,
            "category": category_obj,
            "labels": labels,
            "blocks": blocks,
            "counts": counts,
            "filter_type": type,
            "filter_q": q,
            "schema_upgrade_needed": schema_upgrade_needed,
            "error": error,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


# ----------------------------------------------------------------------------
# Dynamic Pages Builder (Add New Page — no hardcoded pages)
# ----------------------------------------------------------------------------
@app.get("/pages", response_class=HTMLResponse)
async def list_pages(
    request: Request,
    q: str = "",
    status: str = "",
    category: str = "",
) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    categories: list[dict[str, Any]] = []
    pages: list[dict[str, Any]] = []
    schema_upgrade_needed = False
    error: str | None = None

    try:
        categories = repo.list_categories()
        pages = repo.list_pages(search=q, status=status, category=category)
    except CMSSchemaUpgradeNeeded as exc:
        schema_upgrade_needed = True
        error = str(exc)
    except CMSDatabaseError as exc:
        error = str(exc)

    categories_map = {c["slug"]: c["name"] for c in categories if c.get("slug")}

    return _render(
        request,
        "pages.html",
        {
            "page_title": "Pages",
            "active_nav": "pages",
            "sidebar_categories": categories,
            "categories": categories,
            "categories_map": categories_map,
            "pages": pages,
            "filter_q": q,
            "filter_status": status,
            "filter_category": category,
            "schema_upgrade_needed": schema_upgrade_needed,
            "error": error,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.get("/pages/new", response_class=HTMLResponse)
async def new_page_form(request: Request, category: str = "") -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    categories = _load_sidebar_categories(repo)
    return _render(
        request,
        "page_new.html",
        {
            "page_title": "Add New Page",
            "active_nav": "pages",
            "sidebar_categories": categories,
            "categories": categories,
            "preset_category": category,
            "error": None,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.post("/pages/new", response_class=HTMLResponse)
async def create_page_submit(
    request: Request,
    title: str = Form(""),
    slug: str = Form(""),
    description: str = Form(""),
    category: str = Form(""),
    status: str = Form("draft"),
    seo_title: str = Form(""),
    seo_description: str = Form(""),
    sort_order: int = Form(0),
) -> Response:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    _, perms, _ = _get_access(session, repo)
    if not perms.get("can_add"):
        return _redirect_with_flash("/pages", "You do not have permission to add pages.", "error", session=session, refreshed=refreshed)
    safe_status = _effective_status(status, bool(perms.get("can_publish")))

    try:
        created = repo.create_page(
            title=title,
            slug=slug,
            description=description,
            category=category,
            status=safe_status,
            seo_title=seo_title,
            seo_description=seo_description,
            sort_order=sort_order,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        categories = _load_sidebar_categories(repo)
        return _render(
            request,
            "page_new.html",
            {
                "page_title": "Add New Page",
                "active_nav": "pages",
                "sidebar_categories": categories,
                "categories": categories,
                "preset_category": category,
                "schema_upgrade_needed": isinstance(exc, CMSSchemaUpgradeNeeded),
                "error": str(exc),
            },
            session=session,
            repo=repo,
            refreshed=refreshed,
            status_code=400,
        )

    page_id = created.get("id")
    dest = f"/pages/{page_id}" if page_id else "/pages"
    return _redirect_with_flash(
        dest,
        f'Page "{created.get("title", title)}" created! Now add text, image, video, or card blocks.',
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.get("/pages/{page_id}", response_class=HTMLResponse)
async def page_builder(request: Request, page_id: str) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    categories: list[dict[str, Any]] = []
    page: dict[str, Any] | None = None
    blocks: list[dict[str, Any]] = []
    error: str | None = None
    schema_upgrade_needed = False

    try:
        # Parallel fetch of page metadata + its blocks in 1 round-trip
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_cats = pool.submit(repo.list_categories)
            f_page = pool.submit(repo.get_page, page_id)
            f_blocks = pool.submit(repo.list_blocks, page_id=page_id)
            categories = f_cats.result()
            page = f_page.result()
            if not page:
                return _redirect_with_flash(
                    "/pages", "Page not found.", "error", session=session, refreshed=refreshed
                )
            blocks = f_blocks.result()
    except CMSSchemaUpgradeNeeded as exc:
        schema_upgrade_needed = True
        error = str(exc)
    except CMSDatabaseError as exc:
        return _redirect_with_flash("/pages", str(exc), "error", session=session, refreshed=refreshed)

    return _render(
        request,
        "page_builder.html",
        {
            "page_title": f"Page · {page.get('title', '')}" if page else "Page Builder",
            "active_nav": "pages",
            "sidebar_categories": categories,
            "categories": categories,
            "page": page,
            "blocks": blocks,
            "labels": SECTION_LABELS["general"],
            "schema_upgrade_needed": schema_upgrade_needed,
            "error": error,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.post("/pages/{page_id}/edit")
async def edit_page_submit(
    request: Request,
    page_id: str,
    title: str = Form(""),
    slug: str = Form(""),
    description: str = Form(""),
    category: str = Form(""),
    status: str = Form("draft"),
    seo_title: str = Form(""),
    seo_description: str = Form(""),
    sort_order: int = Form(0),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    _, perms, _ = _get_access(session, repo)
    if not perms.get("can_edit"):
        return _redirect_with_flash(f"/pages/{page_id}", "You do not have permission to edit pages.", "error", session=session, refreshed=refreshed)
    can_publish = bool(perms.get("can_publish"))
    safe_status = _effective_status(status, can_publish)

    try:
        updated = repo.update_page(
            page_id,
            title=title,
            slug=slug,
            description=description,
            category=category,
            status=safe_status,
            seo_title=seo_title,
            seo_description=seo_description,
            sort_order=sort_order,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            f"/pages/{page_id}", str(exc), "error", session=session, refreshed=refreshed
        )

    msg = (
        f'Page "{updated.get("title", title)}" saved as draft for Admin approval.'
        if not can_publish
        else f'Page "{updated.get("title", title)}" settings updated.'
    )
    return _redirect_with_flash(
        f"/pages/{page_id}",
        msg,
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.get("/pages/{page_id}/preview", response_class=HTMLResponse)
async def preview_page(request: Request, page_id: str) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    try:
        categories = repo.list_categories()
        page = repo.get_page(page_id)
        if not page:
            return _redirect_with_flash(
                "/pages", "Page not found.", "error", session=session, refreshed=refreshed
            )
        blocks = repo.list_blocks(page_id=page_id)
    except CMSDatabaseError as exc:
        return _redirect_with_flash("/pages", str(exc), "error", session=session, refreshed=refreshed)

    categories_map = {c["slug"]: c["name"] for c in categories if c.get("slug")}
    return _render(
        request,
        "page_preview.html",
        {
            "page_title": f"Preview · {page.get('title', '')}",
            "active_nav": "pages",
            "sidebar_categories": categories,
            "page": page,
            "blocks": blocks,
            "category_name": categories_map.get(page.get("category") or "", page.get("category")),
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.post("/pages/{page_id}/delete")
async def delete_page(request: Request, page_id: str) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    _, perms, _ = _get_access(session, repo)
    if not perms.get("can_delete"):
        return _redirect_with_flash(
            "/pages",
            "You do not have permission to delete pages.",
            "error",
            session=session,
            refreshed=refreshed,
        )

    try:
        repo.delete_page(page_id)
    except CMSDatabaseError as exc:
        return _redirect_with_flash("/pages", str(exc), "error", session=session, refreshed=refreshed)

    return _redirect_with_flash(
        "/pages", "Page and its blocks deleted.", "success", session=session, refreshed=refreshed
    )


# ----------------------------------------------------------------------------
# Content Blocks CRUD (Shared by Pages Builder & Category Sections)
# ----------------------------------------------------------------------------
@app.post("/blocks/new")
async def create_block_submit(
    request: Request,
    page_id: str = Form(""),
    category: str = Form(""),
    block_type: str = Form("text"),
    title: str = Form(""),
    subtitle: str = Form(""),
    content: str = Form(""),
    media_url: str = Form(""),
    thumbnail_url: str = Form(""),
    status: str = Form("published"),
    cta_label: str = Form(""),
    cta_url: str = Form(""),
    email: str = Form(""),
    phone: str = Form(""),
    location: str = Form(""),
    badge: str = Form(""),
    next_url: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    fallback = f"/pages/{page_id}" if page_id else (f"/sections/{category}" if category else "/")
    redirect_to = _safe_next_url(next_url, fallback)
    _, perms, _ = _get_access(session, repo)
    if not perms.get("can_add"):
        return _redirect_with_flash(redirect_to, "You do not have permission to add content blocks.", "error", session=session, refreshed=refreshed)
    can_publish = bool(perms.get("can_publish"))
    safe_status = _effective_status(status, can_publish)
    metadata = _parse_metadata(
        cta_label=cta_label,
        cta_url=cta_url,
        email=email,
        phone=phone,
        location=location,
        badge=badge,
    )

    try:
        repo.create_block(
            page_id=page_id or None,
            category=category or None,
            block_type=block_type,
            title=title,
            subtitle=subtitle,
            content=content,
            media_url=media_url,
            thumbnail_url=thumbnail_url,
            metadata=metadata,
            status=safe_status,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            redirect_to, str(exc), "error", session=session, refreshed=refreshed
        )

    msg = (
        f"{block_type.replace('_', ' ').title()} block saved as draft for Admin approval."
        if not can_publish
        else f"{block_type.replace('_', ' ').title()} block added."
    )
    return _redirect_with_flash(
        redirect_to,
        msg,
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.post("/blocks/{block_id}/edit")
async def edit_block_submit(
    request: Request,
    block_id: str,
    page_id: str = Form(""),
    category: str = Form(""),
    block_type: str = Form("text"),
    title: str = Form(""),
    subtitle: str = Form(""),
    content: str = Form(""),
    media_url: str = Form(""),
    thumbnail_url: str = Form(""),
    status: str = Form("published"),
    cta_label: str = Form(""),
    cta_url: str = Form(""),
    email: str = Form(""),
    phone: str = Form(""),
    location: str = Form(""),
    badge: str = Form(""),
    next_url: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    fallback = f"/pages/{page_id}" if page_id else (f"/sections/{category}" if category else "/text-blocks")
    redirect_to = _safe_next_url(next_url, fallback)
    _, perms, _ = _get_access(session, repo)
    if not perms.get("can_edit"):
        return _redirect_with_flash(redirect_to, "You do not have permission to edit content blocks.", "error", session=session, refreshed=refreshed)
    can_publish = bool(perms.get("can_publish"))
    safe_status = _effective_status(status, can_publish)
    metadata = _parse_metadata(
        cta_label=cta_label,
        cta_url=cta_url,
        email=email,
        phone=phone,
        location=location,
        badge=badge,
    )

    try:
        repo.update_block(
            block_id,
            page_id=page_id or None,
            category=category or None,
            block_type=block_type,
            title=title,
            subtitle=subtitle,
            content=content,
            media_url=media_url,
            thumbnail_url=thumbnail_url,
            metadata=metadata,
            status=safe_status,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            redirect_to, str(exc), "error", session=session, refreshed=refreshed
        )

    msg = "Draft updated (pending Admin approval)." if not can_publish else "Block updated."
    return _redirect_with_flash(
        redirect_to, msg, "success", session=session, refreshed=refreshed
    )


@app.post("/blocks/{block_id}/move")
async def move_block_submit(
    request: Request,
    block_id: str,
    direction: str = Form("up"),
    scope_page_id: str = Form(""),
    scope_category: str = Form(""),
    next_url: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    fallback = f"/pages/{scope_page_id}" if scope_page_id else (
        f"/sections/{scope_category}" if scope_category else "/"
    )
    redirect_to = _safe_next_url(next_url, fallback)
    try:
        repo.move_block(
            block_id,
            direction="up" if direction == "up" else "down",
            scope_page_id=scope_page_id or None,
            scope_category=scope_category or None,
        )
    except CMSDatabaseError as exc:
        return _redirect_with_flash(
            redirect_to, str(exc), "error", session=session, refreshed=refreshed
        )
    return _redirect_with_flash(
        redirect_to, "Block order updated.", "info", session=session, refreshed=refreshed
    )


@app.post("/blocks/{block_id}/toggle")
async def toggle_block_submit(
    request: Request,
    block_id: str,
    next_url: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    redirect_to = _safe_next_url(next_url, "/")
    _, is_admin, _ = _get_role_info(session, repo)
    if not is_admin:
        return _redirect_with_flash(
            redirect_to,
            "Only Admin can publish or unpublish content.",
            "error",
            session=session,
            refreshed=refreshed,
        )
    try:
        updated = repo.toggle_block_status(block_id)
        label = (updated or {}).get("status", "updated")
    except CMSDatabaseError as exc:
        return _redirect_with_flash(
            redirect_to, str(exc), "error", session=session, refreshed=refreshed
        )
    return _redirect_with_flash(
        redirect_to, f"Block marked as {label}.", "success", session=session, refreshed=refreshed
    )


@app.post("/blocks/{block_id}/delete")
async def delete_block_submit(
    request: Request,
    block_id: str,
    next_url: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    redirect_to = _safe_next_url(next_url, "/")
    _, perms, _ = _get_access(session, repo)
    if not perms.get("can_delete"):
        return _redirect_with_flash(
            redirect_to,
            "You do not have permission to delete content blocks.",
            "error",
            session=session,
            refreshed=refreshed,
        )
    try:
        repo.delete_block(block_id)
    except CMSDatabaseError as exc:
        return _redirect_with_flash(
            redirect_to, str(exc), "error", session=session, refreshed=refreshed
        )
    return _redirect_with_flash(
        redirect_to, "Block deleted.", "success", session=session, refreshed=refreshed
    )


# ----------------------------------------------------------------------------
# Text Blocks Library (All reusable text/copy/contact snippets across categories)
# ----------------------------------------------------------------------------
@app.get("/text-blocks", response_class=HTMLResponse)
async def text_blocks_page(
    request: Request,
    category: str = "",
    q: str = "",
) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    categories: list[dict[str, Any]] = []
    blocks: list[dict[str, Any]] = []
    schema_upgrade_needed = False
    error: str | None = None

    try:
        categories = repo.list_categories()
        blocks = repo.list_blocks(
            category=category or None,
            block_types=["text", "heading", "contact_info", "button", "card"],
            search=q,
        )
    except CMSSchemaUpgradeNeeded as exc:
        schema_upgrade_needed = True
        error = str(exc)
    except CMSDatabaseError as exc:
        error = str(exc)

    categories_map = {c["slug"]: c["name"] for c in categories if c.get("slug")}

    return _render(
        request,
        "text_blocks.html",
        {
            "page_title": "Text & Copy Library",
            "active_nav": "text_blocks",
            "sidebar_categories": categories,
            "categories": categories,
            "categories_map": categories_map,
            "blocks": blocks,
            "filter_category": category,
            "filter_q": q,
            "schema_upgrade_needed": schema_upgrade_needed,
            "error": error,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


# ----------------------------------------------------------------------------
# Posts Management (Blog / Articles — kept intact)
# ----------------------------------------------------------------------------
@app.get("/posts", response_class=HTMLResponse)
async def list_posts(
    request: Request,
    q: str = "",
    status: str = "",
    category: str = "",
) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    posts: list[dict[str, Any]] = []
    categories: list[dict[str, Any]] = []
    error: str | None = None
    try:
        categories = repo.list_categories()
        posts = repo.list_posts(search=q, status=status, category=category)
    except CMSDatabaseError as exc:
        error = str(exc)

    categories_map = {c["slug"]: c["name"] for c in categories if c.get("slug")}

    return _render(
        request,
        "posts.html",
        {
            "page_title": "All Posts",
            "active_nav": "posts",
            "sidebar_categories": categories,
            "posts": posts,
            "categories": categories,
            "categories_map": categories_map,
            "filter_q": q,
            "filter_status": status,
            "filter_category": category,
            "error": error,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.get("/posts/new", response_class=HTMLResponse)
async def new_post_form(request: Request) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    categories = _load_sidebar_categories(repo)
    post = {
        "id": None,
        "title": "",
        "slug": "",
        "content": "",
        "author": _default_author(session),
        "status": "draft",
        "category": "",
        "featured_image_url": "",
    }
    return _render(
        request,
        "post_form.html",
        {
            "page_title": "Create Post",
            "active_nav": "new_post",
            "sidebar_categories": categories,
            "mode": "create",
            "post": post,
            "categories": categories,
            "error": None,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.post("/posts/new", response_class=HTMLResponse)
async def create_post_submit(
    request: Request,
    title: str = Form(""),
    slug: str = Form(""),
    content: str = Form(""),
    author: str = Form(""),
    status: str = Form("draft"),
    category: str = Form(""),
    featured_image_url: str = Form(""),
) -> Response:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    _, perms, _ = _get_access(session, repo)
    if not perms.get("can_add"):
        return _redirect_with_flash("/posts", "You do not have permission to create posts.", "error", session=session, refreshed=refreshed)
    can_publish = bool(perms.get("can_publish"))
    safe_status = _effective_status(status, can_publish)

    form_post = {
        "id": None,
        "title": title,
        "slug": slug,
        "content": content,
        "author": author or _default_author(session),
        "status": safe_status,
        "category": category,
        "featured_image_url": featured_image_url,
    }

    try:
        created = repo.create_post(
            title=title,
            slug=slug,
            content=content,
            author=author or _default_author(session),
            status=safe_status,
            category=category,
            featured_image_url=featured_image_url,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        categories = _load_sidebar_categories(repo)
        return _render(
            request,
            "post_form.html",
            {
                "page_title": "Create Post",
                "active_nav": "new_post",
                "sidebar_categories": categories,
                "mode": "create",
                "post": form_post,
                "categories": categories,
                "error": str(exc),
            },
            session=session,
            repo=repo,
            refreshed=refreshed,
            status_code=400,
        )

    if not can_publish:
        msg = f'Post "{created.get("title", title)}" saved as draft and sent to Admin for approval.'
    else:
        label = "published" if created.get("status") == "published" else "saved as draft"
        msg = f'Post "{created.get("title", title)}" {label}.'
    return _redirect_with_flash(
        "/posts",
        msg,
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.get("/posts/{post_id}/edit", response_class=HTMLResponse)
async def edit_post_form(request: Request, post_id: str) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    try:
        post = repo.get_post(post_id)
        categories = repo.list_categories()
    except CMSDatabaseError as exc:
        return _redirect_with_flash("/posts", str(exc), "error", session=session, refreshed=refreshed)

    if not post:
        return _redirect_with_flash(
            "/posts", "Post not found.", "error", session=session, refreshed=refreshed
        )

    return _render(
        request,
        "post_form.html",
        {
            "page_title": f"Edit Post · {post.get('title', '')}",
            "active_nav": "posts",
            "sidebar_categories": categories,
            "mode": "edit",
            "post": post,
            "categories": categories,
            "error": None,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.post("/posts/{post_id}/edit", response_class=HTMLResponse)
async def edit_post_submit(
    request: Request,
    post_id: str,
    title: str = Form(""),
    slug: str = Form(""),
    content: str = Form(""),
    author: str = Form(""),
    status: str = Form("draft"),
    category: str = Form(""),
    featured_image_url: str = Form(""),
) -> Response:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    _, perms, _ = _get_access(session, repo)
    if not perms.get("can_edit"):
        return _redirect_with_flash("/posts", "You do not have permission to edit posts.", "error", session=session, refreshed=refreshed)
    can_publish = bool(perms.get("can_publish"))
    safe_status = _effective_status(status, can_publish)

    form_post = {
        "id": post_id,
        "title": title,
        "slug": slug,
        "content": content,
        "author": author,
        "status": safe_status,
        "category": category,
        "featured_image_url": featured_image_url,
    }

    try:
        updated = repo.update_post(
            post_id,
            title=title,
            slug=slug,
            content=content,
            author=author,
            status=safe_status,
            category=category,
            featured_image_url=featured_image_url,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        categories = _load_sidebar_categories(repo)
        return _render(
            request,
            "post_form.html",
            {
                "page_title": "Edit Post",
                "active_nav": "posts",
                "sidebar_categories": categories,
                "mode": "edit",
                "post": form_post,
                "categories": categories,
                "error": str(exc),
            },
            session=session,
            repo=repo,
            refreshed=refreshed,
            status_code=400,
        )

    msg = (
        f'Post "{updated.get("title", title)}" saved as draft for Admin approval.'
        if not can_publish
        else f'Post "{updated.get("title", title)}" updated.'
    )
    return _redirect_with_flash(
        f"/posts/{post_id}/edit",
        msg,
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.get("/posts/{post_id}/preview", response_class=HTMLResponse)
async def preview_post(request: Request, post_id: str) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    try:
        post = repo.get_post(post_id)
        categories = repo.list_categories()
    except CMSDatabaseError as exc:
        return _redirect_with_flash("/posts", str(exc), "error", session=session, refreshed=refreshed)

    if not post:
        return _redirect_with_flash(
            "/posts", "Post not found.", "error", session=session, refreshed=refreshed
        )

    categories_map = {c["slug"]: c["name"] for c in categories if c.get("slug")}
    return _render(
        request,
        "post_preview.html",
        {
            "page_title": f"Preview · {post.get('title', '')}",
            "active_nav": "posts",
            "sidebar_categories": categories,
            "post": post,
            "category_name": categories_map.get(post.get("category") or "", post.get("category")),
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.post("/posts/{post_id}/delete")
async def delete_post(request: Request, post_id: str) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    _, perms, _ = _get_access(session, repo)
    if not perms.get("can_delete"):
        return _redirect_with_flash(
            "/posts", "You do not have permission to delete posts.", "error", session=session, refreshed=refreshed
        )

    try:
        repo.delete_post(post_id)
    except CMSDatabaseError as exc:
        return _redirect_with_flash("/posts", str(exc), "error", session=session, refreshed=refreshed)

    return _redirect_with_flash(
        "/posts", "Post deleted successfully.", "success", session=session, refreshed=refreshed
    )


# ----------------------------------------------------------------------------
# Categories Management
# ----------------------------------------------------------------------------
@app.get("/categories", response_class=HTMLResponse)
async def categories_page(request: Request) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    categories: list[dict[str, Any]] = []
    error: str | None = None
    try:
        categories = repo.list_categories(include_counts=True)
    except CMSDatabaseError as exc:
        error = str(exc)

    return _render(
        request,
        "categories.html",
        {
            "page_title": "Categories",
            "active_nav": "categories",
            "sidebar_categories": categories,
            "categories": categories,
            "error": error,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.post("/categories")
async def create_category(
    request: Request,
    name: str = Form(""),
    slug: str = Form(""),
    description: str = Form(""),
    section_type: str = Form("general"),
    sort_order: int = Form(0),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    _, perms, _ = _get_access(session, repo)
    if not perms.get("can_manage_categories"):
        return _redirect_with_flash(
            "/categories",
            "You do not have permission to manage categories.",
            "error",
            session=session,
            refreshed=refreshed,
        )

    try:
        created = repo.create_category(
            name=name,
            slug=slug,
            description=description,
            section_type=section_type,
            sort_order=sort_order,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            "/categories", str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        "/categories",
        f'Category "{created.get("name", name)}" created.',
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.post("/categories/{category_id}/edit")
async def edit_category(
    request: Request,
    category_id: str,
    name: str = Form(""),
    slug: str = Form(""),
    description: str = Form(""),
    section_type: str = Form("general"),
    sort_order: int = Form(0),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    _, perms, _ = _get_access(session, repo)
    if not perms.get("can_manage_categories"):
        return _redirect_with_flash(
            "/categories",
            "You do not have permission to manage categories.",
            "error",
            session=session,
            refreshed=refreshed,
        )

    try:
        updated = repo.update_category(
            category_id=category_id,
            name=name,
            slug=slug,
            description=description,
            section_type=section_type,
            sort_order=sort_order,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            "/categories", str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        "/categories",
        f'Category "{updated.get("name", name)}" updated.',
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.post("/categories/{category_id}/delete")
async def delete_category(request: Request, category_id: str) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    _, perms, _ = _get_access(session, repo)
    if not perms.get("can_manage_categories"):
        return _redirect_with_flash(
            "/categories",
            "You do not have permission to delete categories.",
            "error",
            session=session,
            refreshed=refreshed,
        )

    try:
        repo.delete_category(category_id)
    except CMSDatabaseError as exc:
        return _redirect_with_flash(
            "/categories", str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        "/categories",
        "Category deleted. Any linked content is now uncategorized.",
        "success",
        session=session,
        refreshed=refreshed,
    )


# ----------------------------------------------------------------------------
# Upgraded Media Library (Images, Videos, Documents & External Video URLs)
# ----------------------------------------------------------------------------
@app.get("/media", response_class=HTMLResponse)
async def media_page(
    request: Request,
    type: str = "",
    category: str = "",
    q: str = "",
) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    categories: list[dict[str, Any]] = []
    all_media: list[dict[str, Any]] = []
    media_items: list[dict[str, Any]] = []
    error: str | None = None
    try:
        # Single media fetch + cached categories (cut /media round-trips from 3 to 1!)
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_cats = pool.submit(repo.list_categories)
            f_media = pool.submit(repo.list_media)
            categories = f_cats.result()
            all_media = f_media.result()
        media_items = filter_media_list(
            all_media, media_type=type, category=category, search=q
        )
    except CMSDatabaseError as exc:
        error = str(exc)

    counts = {
        "all": len(all_media),
        "image": sum(1 for m in all_media if m.get("media_type") == "image"),
        "video": sum(1 for m in all_media if m.get("media_type") == "video"),
        "document": sum(1 for m in all_media if m.get("media_type") == "document"),
    }
    categories_map = {c["slug"]: c["name"] for c in categories if c.get("slug")}

    active_nav = "media"
    if type == "image":
        active_nav = "media_images"
    elif type == "video":
        active_nav = "media_videos"

    title_map = {
        "image": "Images Library",
        "video": "Videos Library",
        "document": "Documents Library",
    }

    return _render(
        request,
        "media.html",
        {
            "page_title": title_map.get(type, "Media Library"),
            "active_nav": active_nav,
            "sidebar_categories": categories,
            "categories": categories,
            "categories_map": categories_map,
            "media_items": media_items,
            "counts": counts,
            "filter_type": type,
            "filter_category": category,
            "filter_q": q,
            "max_upload_mb": settings.max_upload_bytes // (1024 * 1024),
            "error": error,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.post("/media/upload")
async def media_upload(
    request: Request,
    file: UploadFile = File(...),
    category: str = Form(""),
    alt_text: str = Form(""),
    caption: str = Form(""),
    next_url: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    redirect_to = _safe_next_url(next_url, "/media")
    try:
        content = await file.read(settings.max_upload_bytes + 1)
        uploaded = repo.upload_media(
            filename=file.filename or "upload.png",
            content=content,
            content_type=file.content_type,
            category=category,
            alt_text=alt_text,
            caption=caption,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            redirect_to, str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        redirect_to,
        f'Uploaded "{uploaded.get("file_name", file.filename)}".',
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.post("/media/external")
async def media_add_external(
    request: Request,
    file_name: str = Form(""),
    file_url: str = Form(""),
    media_type: str = Form("video"),
    category: str = Form(""),
    caption: str = Form(""),
    next_url: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    redirect_to = _safe_next_url(next_url, "/media?type=video")
    try:
        saved = repo.add_external_media(
            file_name=file_name,
            file_url=file_url,
            media_type=media_type,
            category=category,
            caption=caption,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            redirect_to, str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        redirect_to,
        f'Added "{saved.get("file_name", "external media")}" to library.',
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.post("/media/{media_id}/delete")
async def media_delete(
    request: Request,
    media_id: str,
    next_url: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    redirect_to = _safe_next_url(next_url, "/media")
    _, perms, _ = _get_access(session, repo)
    if not perms.get("can_delete"):
        return _redirect_with_flash(
            redirect_to,
            "You do not have permission to delete media files.",
            "error",
            session=session,
            refreshed=refreshed,
        )
    try:
        repo.delete_media(media_id)
    except CMSDatabaseError as exc:
        return _redirect_with_flash(
            redirect_to, str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        redirect_to, "Media item deleted.", "success", session=session, refreshed=refreshed
    )


# ----------------------------------------------------------------------------
# Admin Approval Queue (Review & Publish Editor Drafts)
# ----------------------------------------------------------------------------
@app.get("/approvals", response_class=HTMLResponse)
async def approvals_page(request: Request) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    _, is_admin, _ = _get_role_info(session, repo)
    if not is_admin:
        return _redirect_with_flash(
            "/",
            "Your drafts are automatically sent to the Admin approval queue.",
            "info",
            session=session,
            refreshed=refreshed,
        )

    categories = _load_sidebar_categories(repo)
    pending = repo.list_pending_approvals()
    total_pending = (
        len(pending.get("posts", []))
        + len(pending.get("pages", []))
        + len(pending.get("blocks", []))
        + len(pending.get("onboarding", []))
    )

    return _render(
        request,
        "approvals.html",
        {
            "page_title": "Pending Approvals",
            "active_nav": "approvals",
            "sidebar_categories": categories,
            "pending": pending,
            "total_pending": total_pending,
            "error": None,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.post("/approvals/{kind}/{item_id}/approve")
async def approve_pending_item(
    request: Request,
    kind: str,
    item_id: str,
    next_url: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    _, is_admin, _ = _get_role_info(session, repo)
    redirect_to = _safe_next_url(next_url, "/approvals")
    if not is_admin:
        return _redirect_with_flash(
            "/", "Only Admin can approve and publish content.", "error", session=session, refreshed=refreshed
        )

    try:
        repo.approve_item(kind, item_id)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            redirect_to, str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        redirect_to,
        f"{kind.title()} approved and published live!",
        "success",
        session=session,
        refreshed=refreshed,
    )


# ----------------------------------------------------------------------------
# Admin & HR Staff Management (Generate Credentials & Granular Permissions)
# ----------------------------------------------------------------------------
@app.get("/users", response_class=HTMLResponse)
async def users_page(request: Request) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/", "Only Admin or HR can add and manage staff.", "error", session=session, refreshed=refreshed
        )

    categories = _load_sidebar_categories(repo)
    users: list[dict[str, Any]] = []
    schema_upgrade_needed = False
    error: str | None = None
    try:
        users = repo.list_users()
    except CMSSchemaUpgradeNeeded as exc:
        schema_upgrade_needed = True
        error = str(exc)
    except CMSDatabaseError as exc:
        error = str(exc)

    return _render(
        request,
        "users.html",
        {
            "page_title": "Team & Staff Management",
            "active_nav": "users",
            "sidebar_categories": categories,
            "users": users,
            "schema_upgrade_needed": schema_upgrade_needed,
            "error": error,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.get("/users/new", response_class=HTMLResponse)
async def user_add_page(request: Request) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/", "Only Admin or HR can add and manage staff.", "error", session=session, refreshed=refreshed
        )

    categories = _load_sidebar_categories(repo)
    members_by_email: dict[str, dict[str, str]] = {}
    try:
        for cand in repo.list_onboarding_candidates():
            if (cand.get("status") or "").strip().lower() == "active":
                em = (cand.get("email") or "").strip().lower()
                if em:
                    members_by_email[em] = {
                        "email": em,
                        "full_name": (cand.get("full_name") or em.split("@")[0]).strip(),
                        "source": "Active Intern / Staff",
                    }
    except CMSDatabaseError:
        pass
    try:
        for u in repo.list_users():
            em = (u.get("email") or "").strip().lower()
            if em and em not in members_by_email:
                members_by_email[em] = {
                    "email": em,
                    "full_name": (u.get("full_name") or em.split("@")[0]).strip(),
                    "source": "Existing Team Account",
                }
    except (CMSDatabaseError, CMSSchemaUpgradeNeeded):
        pass

    company_members = sorted(members_by_email.values(), key=lambda m: m["full_name"].lower())
    return _render(
        request,
        "user_add.html",
        {
            "page_title": "Add Member",
            "active_nav": "add_member",
            "sidebar_categories": categories,
            "company_members": company_members,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


def _employee_role_counts(employees: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for employee in employees:
        role = str(employee.get("job_title") or employee.get("role") or "Unspecified").strip() or "Unspecified"
        counts[role] = counts.get(role, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def _employee_gender_counts(employees: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"Male": 0, "Female": 0, "Other / undisclosed": 0}
    for employee in employees:
        value = str(employee.get("gender") or "").strip().casefold()
        if value in {"male", "m"}:
            counts["Male"] += 1
        elif value in {"female", "f"}:
            counts["Female"] += 1
        elif value:
            counts["Other / undisclosed"] += 1
    return counts


def _employee_quarterly_counts(employees: list[dict[str, Any]]) -> dict[str, Any]:
    today = datetime.now(timezone.utc).date()
    current_q = (today.month - 1) // 3
    labels: list[str] = []
    values: list[int] = []
    for offset in range(3, -1, -1):
        absolute = today.year * 4 + current_q - offset
        year, quarter_index = divmod(absolute, 4)
        month = quarter_index * 3 + 1
        start = datetime(year, month, 1).date()
        end_year, end_month = (year + 1, 1) if quarter_index == 3 else (year, month + 3)
        end = datetime(end_year, end_month, 1).date()
        count = 0
        for employee in employees:
            raw = employee.get("start_date") or employee.get("created_at")
            try:
                day = datetime.fromisoformat(str(raw).replace("Z", "+00:00")).date()
                if start <= day < end:
                    count += 1
            except Exception:
                pass
        labels.append(f"Q{quarter_index + 1} {year}")
        values.append(count)
    return {"labels": labels, "values": values}


def _parse_intern_info_fields(info_text: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for line in (info_text or "").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            parsed[k.strip().lower()] = v.strip()
    return parsed


_DEMO_NAMES = {"ramu", "vss", "abc", "raju", "modi", "arsh"}


def _is_demo_candidate(row: dict[str, Any]) -> bool:
    cid = str(row.get("id") or "").strip().lower()
    name = str(row.get("full_name") or "").strip().lower()
    email = str(row.get("email") or "").strip().lower()
    if cid.startswith("demo-") or email.endswith("@example.com") or name in _DEMO_NAMES:
        return True
    return False


def _load_company_roster() -> list[dict[str, Any]]:
    roster_path = BASE_DIR / "onboarding_documents" / "company_roster.json"
    if not roster_path.exists():
        return []
    try:
        data = json.loads(roster_path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _merge_company_candidates(db_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    roster_emails: set[str] = set()
    for item in _load_company_roster():
        em = str(item.get("email") or "").strip().lower()
        if em:
            merged[f"roster:{em}"] = dict(item)
            roster_emails.add(em)
    for idx, row in enumerate(db_rows):
        if _is_demo_candidate(row):
            continue
        em = str(row.get("email") or "").strip().lower()
        row_status = str(row.get("status") or "").strip().lower()
        if em and em in roster_emails and row_status in {"active", "offboarded"} and str(row.get("intern_info") or "").strip():
            merged[f"roster:{em}"] = row
            roster_emails.discard(em)
        else:
            row_key = str(row.get("id") or f"row-{idx}")
            merged[f"db:{row_key}"] = row
    return list(merged.values())


@app.get("/team-staff", response_class=HTMLResponse)
async def employee_directory_page(request: Request) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/", "Only HR or Admin can access Employee Directory.", "error", session=session, refreshed=refreshed
        )

    q = str(request.query_params.get("q", "")).strip()[:160]
    try:
        db_candidates = repo.list_onboarding_candidates()
    except CMSDatabaseError:
        db_candidates = []
    candidates = _merge_company_candidates(db_candidates)

    off_by_email: dict[str, dict[str, Any]] = {}
    try:
        for req in repo.list_offboarding_requests():
            snap = req.get("intern_snapshot") if isinstance(req.get("intern_snapshot"), dict) else {}
            em = str(snap.get("email") or req.get("email") or "").strip().lower()
            if em:
                off_by_email[em] = req
    except CMSDatabaseError:
        pass

    employees: list[dict[str, Any]] = []
    for c in candidates:
        em = str(c.get("email") or "").strip().lower()
        info = _parse_intern_info_fields(str(c.get("intern_info") or ""))
        st = str(c.get("status") or "").strip().lower()
        off_rec = off_by_email.get(em)
        is_offboarded = st == "offboarded" or bool(off_rec and str(off_rec.get("status") or "").lower() == "completed")
        onb_status = "Complete" if st in {"active", "offboarded"} else "In progress"
        lifecycle = "Offboarded" if is_offboarded else ("Onboarded" if onb_status == "Complete" else "In onboarding")

        dj = c.get("documents_json") if isinstance(c.get("documents_json"), dict) else {}
        prog = get_portal_progress(dj or None)
        task_total = int(prog.get("total_docs") or 0) + int(prog.get("total_uploads") or 0)
        task_done = int(prog.get("signed_count") or 0) + int(prog.get("uploaded_count") or 0)
        pct = 100 if onb_status == "Complete" else (int(round(task_done * 100 / task_total)) if task_total else 0)

        live_tasks: list[dict[str, Any]] = []
        items_dict = dj.get("items") if isinstance(dj.get("items"), dict) else {}
        sigs_dict = dj.get("signatures") if isinstance(dj.get("signatures"), dict) else {}
        for dk, dv in items_dict.items():
            title = str((dv or {}).get("title") or dk) if isinstance(dv, dict) else str(dk)
            live_tasks.append({"task_name": f"Sign {title}", "is_done": dk in sigs_dict or onb_status == "Complete"})
        uploaded_list = dj.get("uploaded_docs") if isinstance(dj.get("uploaded_docs"), list) else []
        if prog.get("total_uploads"):
            live_tasks.append({
                "task_name": f"Upload Required Documents ({prog.get('uploaded_count', 0)}/{prog.get('total_uploads', 0)})",
                "is_done": int(prog.get("uploaded_count") or 0) >= int(prog.get("total_uploads") or 0) or onb_status == "Complete",
            })
        elif uploaded_list:
            live_tasks.append({"task_name": f"Uploaded {len(uploaded_list)} document(s)", "is_done": True})

        off_tasks_live: list[dict[str, Any]] = []
        off_stage_done = 0
        if off_rec:
            off_state = find_offboarding_portal(
                request_id=str(off_rec.get("id") or ""),
                candidate_id=str(c.get("id") or ""),
            )
            off_prog = get_offboarding_portal_progress(off_state)
            off_dj = (
                (off_state or {}).get("documents_json")
                if isinstance((off_state or {}).get("documents_json"), dict)
                else (off_rec.get("documents_json") if isinstance(off_rec.get("documents_json"), dict) else {})
            )
            off_items = off_dj.get("items") if isinstance(off_dj.get("items"), dict) else {}
            off_sigs = off_dj.get("signatures") if isinstance(off_dj.get("signatures"), dict) else {}
            for ok, ov in off_items.items():
                otitle = str((ov or {}).get("title") or ok) if isinstance(ov, dict) else str(ok)
                off_tasks_live.append({"task_name": otitle, "is_done": ok in off_sigs or is_offboarded})

            off_stage_done = 1
            if off_prog.get("submitted") or off_prog.get("all_signed"):
                off_stage_done = 2
            if off_prog.get("handover_confirmed"):
                off_stage_done = 3
            if off_prog.get("hr_verified"):
                off_stage_done = 4
            if off_prog.get("certificate_generated") or off_prog.get("certificate_sent") or is_offboarded:
                off_stage_done = 5

        raw_start = str(c.get("created_at") or "")
        pretty_start = raw_start[:10] if len(raw_start) >= 10 else raw_start

        emp_row: dict[str, Any] = {
            "id": str(c.get("id") or ""),
            "employee_name": str(c.get("full_name") or em or "Intern"),
            "employee_email": em,
            "department": info.get("department") or "Cloud / Engineering",
            "job_title": info.get("role") or info.get("job title") or "AWS Cloud Intern",
            "manager": info.get("manager") or "",
            "profile_photo_url": "",
            "city": info.get("city") or "",
            "state": info.get("state") or "",
            "gender": info.get("gender") or "",
            "phone": info.get("phone") or "",
            "start_date": pretty_start,
            "created_at": raw_start,
            "onboarding_status": onb_status,
            "is_offboarded": is_offboarded,
            "lifecycle_status": lifecycle,
            "task_done": task_done,
            "task_total": task_total,
            "tasks": live_tasks,
            "progress": pct,
            "offboarding_id": str((off_rec or {}).get("id") or ""),
            "offboarding_record": {
                "last_day": (off_rec or {}).get("last_working_day") or "",
                "tasks": off_tasks_live,
                "stage_done": off_stage_done,
            } if off_rec else None,
        }
        employees.append(emp_row)

    all_employee_rows = [dict(row) for row in employees]
    active = [e for e in employees if not e["is_offboarded"]]
    state_counts: dict[str, int] = {}
    for e in active:
        state = (e.get("state") or "").strip()
        if state:
            state_counts[state] = state_counts.get(state, 0) + 1

    if q:
        needle = q.casefold()
        employees = [
            e for e in employees
            if any(
                needle in str(e.get(k) or "").casefold()
                for k in ("employee_name", "employee_email", "department", "job_title", "id", "city", "state")
            )
        ]

    return _render(
        request,
        "employee_directory.html",
        {
            "page_title": "Employee Directory",
            "active_nav": "team_staff",
            "sidebar_categories": _load_sidebar_categories(repo),
            "employees": employees,
            "all_employee_rows": all_employee_rows,
            "all_employee_count": len(all_employee_rows),
            "onboarded_count": sum(1 for e in active if e.get("onboarding_status") == "Complete"),
            "offboarded_count": sum(1 for e in all_employee_rows if e["is_offboarded"]),
            "active_employee_count": len(active),
            "search_term": q,
            "state_counts": state_counts,
            "role_counts": _employee_role_counts(active),
            "gender_counts": _employee_gender_counts(active),
            "quarterly_counts": _employee_quarterly_counts(all_employee_rows),
            "error": None,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


def _send_onboarding_email(
    *,
    to_email: str,
    full_name: str,
    doc_notes: str = "",
    documents_json: dict[str, Any] | None = None,
    doc_name: str = "",
    doc_bytes: bytes | None = None,
    doc_url: str = "",
    portal_url: str = "",
) -> tuple[bool, str]:
    """Send onboarding signing request email (with self-service portal link) via SMTP."""
    if not settings.has_smtp:
        return False, "SMTP_PASS / GMAIL_APP_PASSWORD not set in .env"

    sender = settings.smtp_from or settings.smtp_user or settings.gmail_sender_email
    msg = EmailMessage()
    msg["Subject"] = "Welcome to F13 Technologies | Begin Your Onboarding"
    msg["From"] = sender
    msg["To"] = to_email

    first_name = (full_name or "").strip().split()[0] if (full_name or "").strip() else "there"
    lines = [
        f"Dear {first_name},",
        "",
        "Welcome to F13 Technologies! We are delighted to have you on board and look forward to being part of your professional journey.",
        "",
        "To get started, please complete your onboarding process by providing the required information through the link below.",
    ]
    if portal_url:
        lines.extend(["", f"Begin Onboarding: {portal_url}"])
    if doc_notes:
        lines.extend(["", f"Note from HR: {doc_notes.strip()}"])
    if doc_url:
        lines.extend(["", f"Extra Attachment ({doc_name or 'Document'}): {doc_url}"])

    lines.extend([
        "",
        "Our HR team will guide you through the next steps and ensure a smooth transition into your new role.",
        "",
        "We look forward to the ideas, energy and perspective you bring to the team.",
        "",
        "Welcome to F13!",
        "",
        "Warm regards,",
        "People & Culture Team",
        "F13 Technologies",
    ])
    msg.set_content("\n".join(lines))

    html_body = templates.get_template("email_onboarding.html").render(
        first_name=first_name,
        portal_url=portal_url or "#",
        doc_notes=(doc_notes or "").strip(),
        doc_url=doc_url or "",
        doc_name=doc_name or "",
    )
    msg.add_alternative(html_body, subtype="html")
    html_part = msg.get_payload()[1]
    logo_path = STATIC_DIR / "img" / "f13-logo.png"
    hero_path = STATIC_DIR / "img" / "f13-welcome-hero.png"
    if logo_path.exists():
        html_part.add_related(
            logo_path.read_bytes(),
            maintype="image",
            subtype="png",
            cid="f13-brand-logo",
        )
    if hero_path.exists():
        html_part.add_related(
            hero_path.read_bytes(),
            maintype="image",
            subtype="png",
            cid="f13-welcome-hero",
        )

    # Initial onboarding email contains only the welcome message and Begin Onboarding link (no .txt or poster attachments).

    if doc_bytes and doc_name:
        mime = mimetypes.guess_type(doc_name)[0] or "application/octet-stream"
        maintype, subtype = mime.split("/", 1) if "/" in mime else ("application", "octet-stream")
        msg.add_attachment(doc_bytes, maintype=maintype, subtype=subtype, filename=doc_name)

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


def _send_hr_submission_email(
    *,
    to_email: str,
    full_name: str,
    intern_email: str,
    phone: str,
    emergency_phone: str,
    address: str,
    signed_count: int,
    uploaded_count: int,
    dashboard_url: str = "",
) -> None:
    """Best-effort notification email to HR when an intern submits their onboarding portal."""
    if not settings.has_smtp or not to_email:
        return
    sender = settings.smtp_from or settings.smtp_user
    msg = EmailMessage()
    msg["Subject"] = f"F13CMS — Onboarding Completed by {full_name}"
    msg["From"] = sender
    msg["To"] = to_email
    lines = [
        f"{full_name} has completed and submitted their self-service onboarding portal.",
        "",
        f"Email: {intern_email}",
        f"Phone: {phone}",
        f"Emergency Phone: {emergency_phone}",
        f"Address: {address}",
        f"Signed Documents: {signed_count}",
        f"Uploaded Files: {uploaded_count}",
    ]
    if dashboard_url:
        lines.extend(["", f"Review in CMS: {dashboard_url}"])
    msg.set_content("\n".join(lines))
    try:
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10) as server:
                server.login(settings.smtp_user, settings.smtp_pass)
                server.send_message(msg)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
                server.starttls()
                server.login(settings.smtp_user, settings.smtp_pass)
                server.send_message(msg)
    except Exception:
        pass


def _send_intern_poster_email(*, to_email: str, full_name: str) -> None:
    """Send the 'Onboarding Complete' HTML email + 'I am Joining F13 Technologies' poster after submission."""
    if not settings.has_smtp or not to_email:
        return
    poster_path = STATIC_DIR / "img" / "f13-joining-poster.jpg"
    logo_path = STATIC_DIR / "img" / "f13-logo.png"
    sender = settings.smtp_from or settings.smtp_user or settings.gmail_sender_email
    first_name = (full_name or "").strip().split()[0] if (full_name or "").strip() else "there"
    msg = EmailMessage()
    msg["Subject"] = "Onboarding Complete | F13 Technologies"
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(
        f"Dear {first_name},\n\n"
        "You're all set! Thank you for completing your onboarding details. Your information has been submitted successfully.\n\n"
        "We're delighted to welcome you to F13 Technologies. Our People & Culture team will review your submission and guide you through any remaining steps.\n\n"
        "Please find your \"I'm Joining F13 Technologies\" welcome graphic attached — feel free to share it on LinkedIn or your preferred social platform!\n\n"
        "Warm regards,\n"
        "People & Culture Team\n"
        "F13 Technologies"
    )
    html_body = templates.get_template("email_onboarding_complete.html").render(first_name=first_name)
    msg.add_alternative(html_body, subtype="html")
    html_part = msg.get_payload()[1]
    if logo_path.exists():
        html_part.add_related(
            logo_path.read_bytes(),
            maintype="image",
            subtype="png",
            cid="f13-brand-logo",
        )
    if poster_path.exists():
        poster_bytes = poster_path.read_bytes()
        html_part.add_related(
            poster_bytes,
            maintype="image",
            subtype="jpeg",
            cid="f13-joining-poster",
        )
        msg.add_attachment(
            poster_bytes,
            maintype="image",
            subtype="jpeg",
            filename="I_am_Joining_F13_Technologies.jpg",
        )
    try:
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10) as server:
                server.login(settings.smtp_user, settings.smtp_pass)
                server.send_message(msg)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
                server.starttls()
                server.login(settings.smtp_user, settings.smtp_pass)
                server.send_message(msg)
    except Exception:
        pass


def _get_portal_repo() -> CMSRepository | None:
    """Return a Supabase repo for public portal access (service role preferred, else anon)."""
    if settings.has_service_role:
        try:
            from supabase import create_client

            client = create_client(settings.supabase_url, settings.supabase_service_role_key)
            return CMSRepository(client)
        except Exception:
            pass
    try:
        return CMSRepository(get_base_client())
    except Exception:
        return None


def _load_portal_candidate(token: str) -> dict[str, Any] | None:
    """Load candidate for a public portal token from local state, RPC, or service role."""
    portal_repo = _get_portal_repo()
    if portal_repo is not None:
        if settings.has_service_role:
            try:
                rows = (
                    portal_repo.client.table("onboarding_candidates")
                    .select("*")
                    .execute()
                ).data or []
                for row in rows:
                    dj = row.get("documents_json") if isinstance(row.get("documents_json"), dict) else {}
                    if row.get("portal_token") == token or dj.get("portal_token") == token:
                        return row
            except Exception:
                pass
        rpc_row = portal_repo.get_onboarding_portal_by_token(token)
        if rpc_row:
            return rpc_row
    return load_portal_state(token)


def _persist_portal_candidate(
    token: str,
    candidate: dict[str, Any],
    *,
    full_name: str | None = None,
    email: str | None = None,
    intern_info: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """Persist portal updates to local snapshot + Supabase (via service role or RPC if available)."""
    dj = candidate.get("documents_json") if isinstance(candidate.get("documents_json"), dict) else {}
    if full_name:
        candidate["full_name"] = full_name
    if email:
        candidate["email"] = email
    if intern_info is not None:
        candidate["intern_info"] = intern_info
    if status:
        candidate["status"] = status
    candidate["documents_json"] = dj
    save_portal_state(token, candidate)

    portal_repo = _get_portal_repo()
    if portal_repo is not None:
        if settings.has_service_role and candidate.get("id"):
            try:
                portal_repo.sync_onboarding_portal_state(
                    str(candidate["id"]),
                    documents_json=dj,
                    full_name=full_name,
                    email=email,
                    intern_info=intern_info,
                    status=status,
                )
            except Exception:
                pass
        else:
            portal_repo.update_onboarding_portal_by_token(
                token,
                documents_json=dj,
                full_name=full_name,
                email=email,
                intern_info=intern_info,
                status=status,
            )
    return candidate


def _build_portal_url(request: Request, token: str) -> str:
    base = str(request.base_url).rstrip("/")
    return f"{base}/onboarding/portal/{token}"


@app.get("/onboarding", response_class=HTMLResponse)
def onboarding_page(request: Request) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/", "Only HR or Admin can access Onboarding.", "error", session=session, refreshed=refreshed
        )

    categories = _load_sidebar_categories(repo)
    candidates: list[dict[str, Any]] = []
    schema_upgrade_needed = False
    error: str | None = None
    try:
        candidates = repo.list_onboarding_candidates()
    except CMSValidationError as exc:
        schema_upgrade_needed = True
        error = str(exc)
    except CMSDatabaseError as exc:
        error = str(exc)

    # Sync any self-service intern portal updates into Supabase & attach portal metadata
    base_url = str(request.base_url).rstrip("/")
    for cand in candidates:
        dj = cand.get("documents_json") if isinstance(cand.get("documents_json"), dict) else {}
        tok = str(cand.get("portal_token") or dj.get("portal_token") or "").strip()
        if tok:
            local_state = load_portal_state(tok)
            if local_state:
                local_dj = local_state.get("documents_json") if isinstance(local_state.get("documents_json"), dict) else {}
                local_prog = get_portal_progress(local_dj)
                db_prog = get_portal_progress(dj)
                if (
                    local_prog["signed_count"] > db_prog["signed_count"]
                    or local_prog["uploaded_count"] > db_prog["uploaded_count"]
                    or (local_prog["submitted"] and not db_prog["submitted"])
                    or (local_state.get("status") == "active" and cand.get("status") != "active")
                ):
                    new_status = "active" if local_state.get("status") == "active" else None
                    new_info = str(local_state.get("intern_info") or "") if local_prog["submitted"] else None
                    try:
                        repo.sync_onboarding_portal_state(
                            str(cand["id"]),
                            documents_json=local_dj,
                            full_name=str(local_state.get("full_name") or ""),
                            email=str(local_state.get("email") or ""),
                            intern_info=new_info,
                            status=new_status,
                        )
                    except Exception:
                        pass
                    cand["documents_json"] = local_dj
                    dj = local_dj
                    if local_state.get("full_name"):
                        cand["full_name"] = local_state["full_name"]
                    if local_state.get("email"):
                        cand["email"] = local_state["email"]
                    if new_info is not None:
                        cand["intern_info"] = new_info
                    if new_status:
                        cand["status"] = new_status
            else:
                save_portal_state(tok, cand)
            cand["portal_token"] = tok
            cand["portal_url"] = f"{base_url}/onboarding/portal/{tok}"
            cand["gmail_compose_url"] = build_gmail_compose_url(
                to_email=str(cand.get("email") or ""),
                full_name=str(cand.get("full_name") or ""),
                base_url=base_url,
                candidate_id=str(cand.get("id") or ""),
                doc_notes=str(cand.get("doc_notes") or ""),
                sent_doc_name=str(cand.get("sent_doc_name") or ""),
                sent_doc_url=str(cand.get("sent_doc_url") or ""),
                portal_url=cand["portal_url"],
                sender_email=settings.gmail_sender_email,
            )
        else:
            cand["portal_token"] = ""
            cand["portal_url"] = ""
            cand["gmail_compose_url"] = ""
        cand["portal_progress"] = get_portal_progress(dj)

    rejected_candidates = [c for c in candidates if (c.get("status") or "") == "rejected"]
    pending_candidates = [c for c in candidates if (c.get("status") or "") == "pending_admin"]
    hr_verification_candidates = [
        c for c in candidates
        if (c.get("status") or "") == "processing" and (c.get("portal_progress") or {}).get("submitted")
    ]
    processing_candidates = [
        c for c in candidates
        if (c.get("status") or "") == "processing" and not (c.get("portal_progress") or {}).get("submitted")
    ]
    offboarded_candidate_ids: set[str] = set()
    try:
        for req in repo.list_offboarding_requests():
            cid = str(req.get("candidate_id") or "")
            if cid:
                offboarded_candidate_ids.add(cid)
    except Exception:
        pass
    active_candidates = [
        c for c in _merge_company_candidates(candidates)
        if (c.get("status") or "") == "active" and str(c.get("id") or "") not in offboarded_candidate_ids
    ]
    active_interns_demo = False

    raw_compose = (request.query_params.get("compose_url") or "").strip()
    pending_compose_url = raw_compose if raw_compose.startswith("https://mail.google.com/") else ""
    pending_compose_to = (request.query_params.get("compose_to") or "").strip()

    return _render(
        request,
        "onboarding.html",
        {
            "page_title": "Onboard",
            "active_nav": "onboarding",
            "sidebar_categories": categories,
            "rejected_candidates": rejected_candidates,
            "pending_candidates": pending_candidates,
            "hr_verification_candidates": hr_verification_candidates,
            "processing_candidates": processing_candidates,
            "active_candidates": active_candidates,
            "active_interns_demo": active_interns_demo,
            "doc_templates": get_master_templates_for_ui(),
            "joining_poster_url": JOINING_POSTER_URL,
            "has_smtp": settings.has_smtp,
            "gmail_sender_email": settings.gmail_sender_email,
            "pending_compose_url": pending_compose_url,
            "pending_compose_to": pending_compose_to,
            "schema_upgrade_needed": schema_upgrade_needed,
            "error": error,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


async def _parse_onboarding_documents(request: Request, intern_name: str) -> dict[str, Any]:
    """Read checked document keys and per-intern edited bodies from form submission."""
    form = await request.form()
    selected_keys: list[str] = []
    edited_bodies: dict[str, str] = {}
    for tmpl in ONBOARDING_DOC_TEMPLATES:
        key = tmpl["key"]
        if form.get(f"doc_select_{key}"):
            selected_keys.append(key)
        body_val = form.get(f"doc_body_{key}")
        if isinstance(body_val, str) and body_val.strip():
            edited_bodies[key] = body_val
    include_poster = bool(form.get("include_poster"))
    return build_sending_documents(
        selected_keys=selected_keys,
        edited_bodies=edited_bodies,
        intern_name=intern_name,
        include_poster=include_poster,
    )


def _parse_doc_blocks_for_print(raw_body: str, doc_title: str) -> list[dict[str, str]]:
    """Convert sending-copy plain text into cleanly formatted PDF-style blocks."""
    import re

    blocks: list[dict[str, str]] = []
    title_norm = (doc_title or "").strip().lower()
    skip_sig_tail = False
    for raw_line in (raw_body or "").splitlines():
        line = raw_line.strip()
        if not line:
            if blocks and blocks[-1]["kind"] != "spacer":
                blocks.append({"kind": "spacer"})
            continue

        low = line.lower()
        # Skip duplicate top title / address / signature lines already rendered in letterhead/footer
        if low == "strictly private and confidential":
            continue

        if not blocks and (
            low == title_norm
            or low.startswith("fxiii enhance private limited")
            or low.startswith("fxiii enhance pvt ltd")
            or low.startswith("regd. add:")
            or low.startswith("cin:")
            or low.startswith("gstin:")
            or low.startswith("website: www.f13.tech")
            or low == "terms of internship"
            or low == "intern non-disclosure and confidentiality agreement"
            or low == "documents to be submitted by you"
            or low.startswith("notice — company policies")
        ):
            continue

        if low.startswith("authorised signatory") or low.startswith("candidate's signature"):
            skip_sig_tail = True
            continue
        if skip_sig_tail and (
            low.startswith("fxiii enhance") or low.startswith("signature:") or low.startswith("name:")
        ):
            continue
        skip_sig_tail = False

        if line.startswith("[ ] ") or line.startswith("☐ "):
            blocks.append({"kind": "check", "text": line.split(" ", 1)[1].strip() if line.startswith("☐ ") else line[4:].strip()})
        elif line.startswith("- ") or line.startswith("• "):
            blocks.append({"kind": "bullet", "text": line[2:].strip()})
        elif re.match(r"^(Date|Effective Date):\s*", line) and len(line) < 40 and not blocks:
            blocks.append({"kind": "date_right", "text": line.split(":", 1)[1].strip()})
        elif re.match(r"^(STRICTLY PRIVATE AND CONFIDENTIAL|ANNEXURE-I.*)$", line, re.I):
            blocks.append({"kind": "heading", "text": line})
        elif re.match(r"^[A-Z][A-Za-z &/\-()]{2,34}:\s+.+$", line) and not re.match(r"^\d+\.", line):
            k, v = line.split(":", 1)
            blocks.append({"kind": "kv", "key": k.strip(), "val": v.strip()})
        else:
            blocks.append({"kind": "para", "text": line})
    return blocks


@app.get("/offer-letter-generator", response_class=HTMLResponse)
def offer_letter_generator_page(request: Request) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/",
            "Only HR or Admin can access Offer Letter Generator.",
            "error",
            session=session,
            refreshed=refreshed,
        )

    templates_ui = get_master_templates_for_ui()
    offer_tmpl = next((t["default_body"] for t in templates_ui if t["key"] == "offer_letter"), "")
    return _render(
        request,
        "offer_letter_generator.html",
        {
            "page_title": "Offer Letter Generator",
            "active_nav": "offer_letter_generator",
            "sidebar_categories": _load_sidebar_categories(repo),
            "offer_template": offer_tmpl,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.post("/offer-letter-generator/preview", response_class=HTMLResponse)
async def offer_letter_generator_preview(request: Request) -> Response:
    session, repo, _ = _resolve_auth(request)
    if not session or not repo:
        raise HTTPException(status_code=401, detail="Please sign in.")
    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        raise HTTPException(status_code=403, detail="Access denied.")

    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    intern_name = str(payload.get("intern_name") or "").strip() or "Candidate"
    raw_body = str(payload.get("body") or "")
    parsed_blocks = _parse_doc_blocks_for_print(raw_body, "Offer Letter")

    return templates.TemplateResponse(
        request=request,
        name="onboarding_doc_print.html",
        context={
            "doc_key": "offer_letter",
            "doc_title": "Offer Letter",
            "short_title": "Offer Letter",
            "banner_title": "STRICTLY PRIVATE AND CONFIDENTIAL",
            "intern_name": intern_name,
            "intern_email": "",
            "is_edited": False,
            "is_letterhead": True,
            "parsed_blocks": parsed_blocks,
        },
    )


@app.post("/offer-letter-generator/download")
async def offer_letter_generator_download(request: Request) -> Response:
    session, repo, _ = _resolve_auth(request)
    if not session or not repo:
        raise HTTPException(status_code=401, detail="Please sign in.")
    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        raise HTTPException(status_code=403, detail="Access denied.")

    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    intern_name = str(payload.get("intern_name") or "").strip() or "Candidate"
    raw_body = str(payload.get("body") or "")
    parsed_blocks = _parse_doc_blocks_for_print(raw_body, "Offer Letter")
    pdf_bytes = build_onboarding_doc_pdf(
        doc_key="offer_letter",
        banner_title="STRICTLY PRIVATE AND CONFIDENTIAL",
        intern_name=intern_name,
        parsed_blocks=parsed_blocks,
        is_letterhead=True,
        signature=None,
    )
    safe_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", f"Offer-Letter-{intern_name}").strip("-") or "Offer-Letter"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_slug}.pdf"'},
    )


@app.post("/onboarding/preview-doc", response_class=HTMLResponse)
async def onboarding_preview_doc(request: Request) -> Response:
    """Render exact printable/portal A4 document preview for HR before sending."""
    session, repo, _ = _resolve_auth(request)
    if not session or not repo:
        raise HTTPException(status_code=401, detail="Please sign in.")
    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        raise HTTPException(status_code=403, detail="Access denied.")

    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    doc_key = str(payload.get("doc_key") or "offer_letter").strip()
    tmpl = next((t for t in ONBOARDING_DOC_TEMPLATES if t["key"] == doc_key), None)
    doc_title = str(payload.get("doc_title") or (tmpl["title"] if tmpl else doc_key)).strip()
    short_title = str(tmpl["short_title"] if tmpl else doc_title)
    is_letterhead = doc_key in {"offer_letter", "terms", "nda", "notice", "checklist"}
    banner_map = {
        "offer_letter": "STRICTLY PRIVATE AND CONFIDENTIAL",
        "terms": "TERMS OF INTERNSHIP",
        "nda": "Intern Non-Disclosure and Confidentiality Agreement",
        "notice": "NOTICE",
        "checklist": "DOCUMENTS TO BE SUBMITTED BY YOU",
    }
    intern_name = str(payload.get("intern_name") or "").strip() or "[Candidate Name]"
    intern_email = str(payload.get("intern_email") or "").strip() or "candidate@example.com"
    raw_body = str(payload.get("body") or "")
    parsed_blocks = _parse_doc_blocks_for_print(raw_body, doc_title)

    return templates.TemplateResponse(
        request=request,
        name="onboarding_doc_print.html",
        context={
            "doc_key": doc_key,
            "doc_title": doc_title,
            "short_title": short_title,
            "banner_title": banner_map.get(doc_key, doc_title),
            "intern_name": intern_name,
            "intern_email": intern_email,
            "is_edited": False,
            "is_letterhead": is_letterhead,
            "parsed_blocks": parsed_blocks,
        },
    )


@app.get("/onboarding/{candidate_id}/doc/{doc_key}", response_class=HTMLResponse)
def onboarding_doc_view(request: Request, candidate_id: str, doc_key: str) -> Response:
    """View / print a single intern's exact sending copy styled like the F13 PDF."""
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        return _redirect_with_flash("/", "Access denied.", "error", session=session, refreshed=refreshed)

    cand = repo.get_onboarding_candidate(candidate_id)
    if not cand:
        raise HTTPException(status_code=404, detail="Onboarding candidate not found.")

    docs_json = cand.get("documents_json") if isinstance(cand.get("documents_json"), dict) else {}
    items = docs_json.get("items") if isinstance(docs_json, dict) else {}
    doc = items.get(doc_key) if isinstance(items, dict) else None
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found in this onboarding kit.")

    doc_title = str(doc.get("title") or doc_key)
    short_title = str(doc.get("short_title") or doc_title)
    is_letterhead = doc_key in {"offer_letter", "terms", "nda", "notice", "checklist"}
    banner_map = {
        "offer_letter": "STRICTLY PRIVATE AND CONFIDENTIAL",
        "terms": "TERMS OF INTERNSHIP",
        "nda": "Intern Non-Disclosure and Confidentiality Agreement",
        "notice": "NOTICE",
        "checklist": "DOCUMENTS TO BE SUBMITTED BY YOU",
    }
    raw_body, keep_edited = upgrade_legacy_doc_body(
        doc_key, str(doc.get("body") or ""), str(cand.get("full_name") or "")
    )
    parsed_blocks = _parse_doc_blocks_for_print(raw_body, doc_title)

    return templates.TemplateResponse(
        request=request,
        name="onboarding_doc_print.html",
        context={
            "doc_key": doc_key,
            "doc_title": doc_title,
            "short_title": short_title,
            "banner_title": banner_map.get(doc_key, doc_title),
            "intern_name": str(cand.get("full_name") or ""),
            "intern_email": str(cand.get("email") or ""),
            "is_edited": bool(doc.get("edited")) if keep_edited else False,
            "is_letterhead": is_letterhead,
            "parsed_blocks": parsed_blocks,
        },
    )


@app.post("/onboarding")
async def onboarding_create_submit(
    request: Request,
    full_name: str = Form(""),
    email: str = Form(""),
    doc_notes: str = Form(""),
    document: UploadFile | None = File(None),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/", "Only HR or Admin can start onboarding.", "error", session=session, refreshed=refreshed
        )

    name_clean = (full_name or "").strip()
    email_clean = (email or "").strip().lower()
    if not name_clean or not email_clean or "@" not in email_clean:
        return _redirect_with_flash(
            "/onboarding",
            "Please enter a valid intern name and email address.",
            "error",
            session=session,
            refreshed=refreshed,
        )

    sent_doc_name = ""
    sent_doc_url = ""
    if document and document.filename:
        doc_bytes = await document.read()
        if doc_bytes:
            try:
                sent_doc_name, sent_doc_url = repo.upload_onboarding_document(
                    filename=document.filename,
                    content=doc_bytes,
                    content_type=document.content_type,
                    folder="onboarding/sent",
                )
            except (CMSValidationError, CMSDatabaseError) as exc:
                return _redirect_with_flash(
                    "/onboarding", str(exc), "error", session=session, refreshed=refreshed
                )

    documents_json = await _parse_onboarding_documents(request, name_clean)
    portal_token = generate_portal_token()
    documents_json["portal_token"] = portal_token
    documents_json["portal_sent_at"] = datetime.now(timezone.utc).isoformat()
    documents_json.setdefault("signatures", {})
    documents_json.setdefault("uploaded_docs", [])
    portal_url = _build_portal_url(request, portal_token)

    email_sent, email_err = _send_onboarding_email(
        to_email=email_clean,
        full_name=name_clean,
        doc_notes=doc_notes,
        documents_json=documents_json,
        doc_name=sent_doc_name,
        doc_url=sent_doc_url,
        portal_url=portal_url,
    )

    try:
        created = repo.create_onboarding_candidate(
            full_name=name_clean,
            email=email_clean,
            doc_notes=doc_notes,
            documents_json=documents_json,
            sent_doc_name=sent_doc_name,
            sent_doc_url=sent_doc_url,
            email_sent=email_sent,
            added_by=session.email,
            status="processing",
        )
        save_portal_state(portal_token, created, storage_client=getattr(repo, "client", None))
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            "/onboarding", str(exc), "error", session=session, refreshed=refreshed
        )

    if email_sent:
        sender = settings.smtp_from or settings.smtp_user or settings.gmail_sender_email
        msg = (
            f'Onboarding link & instructions sent from {sender} to "{email_clean}"! '
            "Intern can now view, sign documents & submit details."
        )
        cat = "success"
        redirect_target = "/onboarding"
    else:
        compose_url = build_gmail_compose_url(
            to_email=email_clean,
            full_name=name_clean,
            base_url=str(request.base_url).rstrip("/"),
            candidate_id=str(created.get("id") or ""),
            doc_notes=doc_notes,
            sent_doc_name=sent_doc_name,
            sent_doc_url=sent_doc_url,
            portal_url=portal_url,
            sender_email=settings.gmail_sender_email,
        )
        msg = (
            f'Onboarding portal created for "{name_clean}". '
            f'Click "Send via Gmail ({settings.gmail_sender_email})" below to send the link & instructions to {email_clean}.'
        )
        cat = "warning"
        redirect_target = (
            f"/onboarding?compose_url={quote(compose_url, safe='')}&compose_to={quote(email_clean, safe='')}"
        )

    return _redirect_with_flash(
        redirect_target,
        msg,
        cat,
        session=session,
        refreshed=refreshed,
    )


@app.post("/onboarding/{candidate_id}/send-link")
async def onboarding_send_portal_link(request: Request, candidate_id: str) -> RedirectResponse:
    """Generate/resend a direct self-service onboarding portal link to the intern."""
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/", "Only HR or Admin can send onboarding links.", "error", session=session, refreshed=refreshed
        )

    cand = repo.get_onboarding_candidate(candidate_id)
    if not cand:
        return _redirect_with_flash(
            "/onboarding", "Onboarding candidate not found.", "error", session=session, refreshed=refreshed
        )

    dj = dict(cand.get("documents_json") or {}) if isinstance(cand.get("documents_json"), dict) else {}
    token = str(cand.get("portal_token") or dj.get("portal_token") or "").strip() or generate_portal_token()
    dj["portal_token"] = token
    dj.setdefault("portal_sent_at", datetime.now(timezone.utc).isoformat())
    dj.setdefault("signatures", {})
    dj.setdefault("uploaded_docs", [])
    portal_url = _build_portal_url(request, token)

    email_sent, email_err = _send_onboarding_email(
        to_email=str(cand.get("email") or ""),
        full_name=str(cand.get("full_name") or ""),
        doc_notes=str(cand.get("doc_notes") or ""),
        documents_json=dj,
        doc_name=str(cand.get("sent_doc_name") or ""),
        doc_url=str(cand.get("sent_doc_url") or ""),
        portal_url=portal_url,
    )

    try:
        updated = repo.sync_onboarding_portal_state(
            candidate_id,
            documents_json=dj,
            status="processing" if cand.get("status") != "active" else "active",
        )
        updated.setdefault("id", candidate_id)
        updated.setdefault("full_name", cand.get("full_name", ""))
        updated.setdefault("email", cand.get("email", ""))
        updated.setdefault("doc_notes", cand.get("doc_notes", ""))
        updated.setdefault("added_by", cand.get("added_by", ""))
        save_portal_state(token, updated, storage_client=getattr(repo, "client", None))
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            "/onboarding", str(exc), "error", session=session, refreshed=refreshed
        )

    if email_sent:
        sender = settings.smtp_from or settings.smtp_user or settings.gmail_sender_email
        msg = f'Onboarding portal link & instructions emailed from {sender} to "{cand.get("email", "")}".'
        cat = "success"
        redirect_target = "/onboarding"
    else:
        to_email = str(cand.get("email") or "")
        compose_url = build_gmail_compose_url(
            to_email=to_email,
            full_name=str(cand.get("full_name") or ""),
            base_url=str(request.base_url).rstrip("/"),
            candidate_id=candidate_id,
            doc_notes=str(cand.get("doc_notes") or ""),
            sent_doc_name=str(cand.get("sent_doc_name") or ""),
            sent_doc_url=str(cand.get("sent_doc_url") or ""),
            portal_url=portal_url,
            sender_email=settings.gmail_sender_email,
        )
        msg = (
            f'Portal link ready for {cand.get("full_name", "the intern")}. '
            f'Click "Send via Gmail ({settings.gmail_sender_email})" below to send it.'
        )
        cat = "warning"
        redirect_target = (
            f"/onboarding?compose_url={quote(compose_url, safe='')}&compose_to={quote(to_email, safe='')}"
        )
    return _redirect_with_flash(redirect_target, msg, cat, session=session, refreshed=refreshed)


# ----------------------------------------------------------------------------
# Public Self-Service Intern Onboarding Portal (Tokenized Link — No Login)
# ----------------------------------------------------------------------------
@app.get("/onboarding/portal/{token}", response_class=HTMLResponse)
def onboarding_portal_page(request: Request, token: str) -> Response:
    cand = _load_portal_candidate(token)
    if not cand:
        raise HTTPException(status_code=404, detail="Onboarding link is invalid or expired.")

    dj = cand.get("documents_json") if isinstance(cand.get("documents_json"), dict) else {}
    items = dj.get("items") if isinstance(dj.get("items"), dict) else {}
    signatures = dj.get("signatures") if isinstance(dj.get("signatures"), dict) else {}
    uploaded_docs = dj.get("uploaded_docs") if isinstance(dj.get("uploaded_docs"), list) else []
    submission = dj.get("intern_submission") if isinstance(dj.get("intern_submission"), dict) else {}
    progress = get_portal_progress(dj)

    return templates.TemplateResponse(
        request=request,
        name="onboarding_portal.html",
        context={
            "token": token,
            "candidate": cand,
            "docs_items": items,
            "signatures": signatures,
            "uploaded_docs": uploaded_docs,
            "submission": submission,
            "progress": progress,
            "include_poster": bool(dj.get("include_poster")),
            "joining_poster_url": JOINING_POSTER_URL,
            "upload_types": REQUIRED_UPLOAD_TYPES,
        },
    )


@app.get("/onboarding/portal/{token}/doc/{doc_key}", response_class=HTMLResponse)
def onboarding_portal_doc_view(request: Request, token: str, doc_key: str) -> Response:
    cand = _load_portal_candidate(token)
    if not cand:
        raise HTTPException(status_code=404, detail="Onboarding link is invalid or expired.")

    dj = cand.get("documents_json") if isinstance(cand.get("documents_json"), dict) else {}
    items = dj.get("items") if isinstance(dj.get("items"), dict) else {}
    doc = items.get(doc_key) if isinstance(items, dict) else None
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found in this onboarding kit.")

    signatures = dj.get("signatures") if isinstance(dj.get("signatures"), dict) else {}
    sig = signatures.get(doc_key) if isinstance(signatures.get(doc_key), dict) else None

    doc_title = str(doc.get("title") or doc_key)
    short_title = str(doc.get("short_title") or doc_title)
    is_letterhead = doc_key in {"offer_letter", "terms", "nda", "notice", "checklist"}
    banner_map = {
        "offer_letter": "STRICTLY PRIVATE AND CONFIDENTIAL",
        "terms": "TERMS OF INTERNSHIP",
        "nda": "Intern Non-Disclosure and Confidentiality Agreement",
        "notice": "NOTICE",
        "checklist": "DOCUMENTS TO BE SUBMITTED BY YOU",
    }
    raw_body, keep_edited = upgrade_legacy_doc_body(
        doc_key, str(doc.get("body") or ""), str(cand.get("full_name") or "")
    )
    parsed_blocks = _parse_doc_blocks_for_print(raw_body, doc_title)

    return templates.TemplateResponse(
        request=request,
        name="onboarding_doc_print.html",
        context={
            "doc_key": doc_key,
            "doc_title": doc_title,
            "short_title": short_title,
            "banner_title": banner_map.get(doc_key, doc_title),
            "intern_name": str(cand.get("full_name") or ""),
            "intern_email": str(cand.get("email") or ""),
            "is_edited": bool(doc.get("edited")) if keep_edited else False,
            "is_letterhead": is_letterhead,
            "parsed_blocks": parsed_blocks,
            "signature": sig,
        },
    )


@app.get("/onboarding/portal/{token}/doc/{doc_key}/download")
def onboarding_portal_doc_download(token: str, doc_key: str) -> Response:
    """Direct PDF download of a candidate's signed onboarding document."""
    cand = _load_portal_candidate(token)
    if not cand:
        raise HTTPException(status_code=404, detail="Onboarding link is invalid or expired.")

    dj = cand.get("documents_json") if isinstance(cand.get("documents_json"), dict) else {}
    items = dj.get("items") if isinstance(dj.get("items"), dict) else {}
    doc = items.get(doc_key) if isinstance(items, dict) else None
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found in this onboarding kit.")

    signatures = dj.get("signatures") if isinstance(dj.get("signatures"), dict) else {}
    sig = signatures.get(doc_key) if isinstance(signatures.get(doc_key), dict) else None

    doc_title = str(doc.get("title") or doc_key)
    is_letterhead = doc_key in {"offer_letter", "terms", "nda", "notice", "checklist"}
    banner_map = {
        "offer_letter": "STRICTLY PRIVATE AND CONFIDENTIAL",
        "terms": "TERMS OF INTERNSHIP",
        "nda": "Intern Non-Disclosure and Confidentiality Agreement",
        "notice": "NOTICE",
        "checklist": "DOCUMENTS TO BE SUBMITTED BY YOU",
    }
    raw_body, _ = upgrade_legacy_doc_body(
        doc_key, str(doc.get("body") or ""), str(cand.get("full_name") or "")
    )
    parsed_blocks = _parse_doc_blocks_for_print(raw_body, doc_title)
    pdf_bytes = build_onboarding_doc_pdf(
        doc_key=doc_key,
        banner_title=banner_map.get(doc_key, doc_title),
        intern_name=str(cand.get("full_name") or ""),
        parsed_blocks=parsed_blocks,
        is_letterhead=is_letterhead,
        signature=sig,
    )
    safe_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", f"{doc_title}-{cand.get('full_name') or ''}").strip("-") or doc_key
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_slug}.pdf"'},
    )


@app.get("/onboarding/portal/{token}/file/{stored_name}")
def onboarding_portal_file_view(token: str, stored_name: str) -> Response:
    cand = _load_portal_candidate(token)
    if not cand:
        raise HTTPException(status_code=404, detail="Onboarding link is invalid or expired.")
    dj = cand.get("documents_json") if isinstance(cand.get("documents_json"), dict) else {}
    uploaded_docs = dj.get("uploaded_docs") if isinstance(dj.get("uploaded_docs"), list) else []
    allowed = any(isinstance(f, dict) and f.get("stored_name") == stored_name for f in uploaded_docs)
    if not allowed:
        raise HTTPException(status_code=404, detail="File not found.")
    path = get_portal_upload_path(stored_name)
    if not path:
        raise HTTPException(status_code=404, detail="File not found.")
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return Response(
        content=path.read_bytes(),
        media_type=mime,
        headers={"Content-Disposition": f'inline; filename="{path.name}"'},
    )


async def _capture_signer_audit_network(request: Request) -> tuple[str, str]:
    """Extract client IP and optional approximate coordinates for signature audit metadata."""
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    raw_ip = forwarded or (request.client.host if request.client else "")
    raw_ip = raw_ip.strip()
    if not raw_ip:
        return "", ""
    try:
        parsed_ip = ipaddress.ip_address(raw_ip)
    except ValueError:
        return raw_ip[:64], ""
    if not parsed_ip.is_global:
        return parsed_ip.compressed, ""
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            resp = await client.get(
                f"https://ipwho.is/{parsed_ip.compressed}",
                params={"fields": "success,latitude,longitude"},
            )
            resp.raise_for_status()
            data = resp.json()
        lat = float(data["latitude"])
        lon = float(data["longitude"])
        if data.get("success") is True and -90 <= lat <= 90 and -180 <= lon <= 180:
            return parsed_ip.compressed, f"{lat:.6f}, {lon:.6f}"
    except Exception:
        pass
    return parsed_ip.compressed, ""


@app.post("/onboarding/portal/{token}/sign/{doc_key}")
async def onboarding_portal_sign_doc(request: Request, token: str, doc_key: str) -> JSONResponse:
    cand = _load_portal_candidate(token)
    if not cand:
        return JSONResponse({"ok": False, "error": "Onboarding link is invalid or expired."}, status_code=404)

    dj = dict(cand.get("documents_json") or {}) if isinstance(cand.get("documents_json"), dict) else {}
    items = dj.get("items") if isinstance(dj.get("items"), dict) else {}
    if doc_key not in items:
        return JSONResponse({"ok": False, "error": "Document not found."}, status_code=404)

    cur_progress = get_portal_progress(dj)
    if not cur_progress["all_uploads_done"]:
        return JSONResponse(
            {
                "ok": False,
                "error": (
                    f"Please upload all {cur_progress['required_uploads_total']} required documents first "
                    f"({cur_progress['required_uploads_done']}/{cur_progress['required_uploads_total']} uploaded)."
                ),
            },
            status_code=400,
        )

    payload = await request.json()
    signed_name = str(payload.get("signed_name") or "").strip()[:120]
    consent = bool(payload.get("consent"))
    sig_data = str(payload.get("signature_data") or "").strip()
    if sig_data and not sig_data.startswith("data:image/png;base64,"):
        sig_data = ""
    device_id = str(payload.get("device_id") or "").strip()[:64]
    if not signed_name:
        return JSONResponse({"ok": False, "error": "Please type your full name to sign."}, status_code=400)
    if not consent:
        return JSONResponse({"ok": False, "error": "Please check the consent box to confirm your signature."}, status_code=400)

    signatures = dict(dj.get("signatures") or {}) if isinstance(dj.get("signatures"), dict) else {}
    now_iso = datetime.now(timezone.utc).isoformat()
    signer_ip, ip_coords = await _capture_signer_audit_network(request)
    signatures[doc_key] = {
        "signed_name": signed_name,
        "signature_data": sig_data[:250000] if sig_data else "",
        "device_id": device_id,
        "signer_ip": signer_ip,
        "ip_coordinates": ip_coords,
        "signed_at": now_iso,
        "consent": True,
    }
    dj["signatures"] = signatures
    cand["documents_json"] = dj
    _persist_portal_candidate(token, cand)
    progress = get_portal_progress(dj)
    return JSONResponse({"ok": True, "doc_key": doc_key, "signature": signatures[doc_key], "progress": progress})


@app.post("/onboarding/portal/{token}/upload")
async def onboarding_portal_upload_doc(
    request: Request,
    token: str,
    doc_type: str = Form("Other Supporting Document"),
    file: UploadFile = File(...),
) -> JSONResponse:
    cand = _load_portal_candidate(token)
    if not cand:
        return JSONResponse({"ok": False, "error": "Onboarding link is invalid or expired."}, status_code=404)

    if not file or not file.filename:
        return JSONResponse({"ok": False, "error": "Please select a file to upload."}, status_code=400)

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_PORTAL_UPLOAD_EXTS:
        return JSONResponse(
            {"ok": False, "error": "Allowed file types: PDF, PNG, JPG, JPEG, WEBP."},
            status_code=400,
        )

    content = await file.read()
    if not content:
        return JSONResponse({"ok": False, "error": "Uploaded file is empty."}, status_code=400)
    if len(content) > MAX_PORTAL_UPLOAD_BYTES:
        return JSONResponse({"ok": False, "error": "File is too large (max 15 MB)."}, status_code=400)

    stored_name, display_name = save_portal_upload_file(file.filename, content)
    entry = {
        "id": uuid.uuid4().hex[:12],
        "doc_type": (doc_type or "Other Supporting Document").strip()[:100],
        "name": display_name[:180],
        "stored_name": stored_name,
        "url": f"/onboarding/portal/{token}/file/{stored_name}",
        "size": len(content),
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }

    dj = dict(cand.get("documents_json") or {}) if isinstance(cand.get("documents_json"), dict) else {}
    uploaded_docs = list(dj.get("uploaded_docs") or []) if isinstance(dj.get("uploaded_docs"), list) else []
    uploaded_docs.append(entry)
    dj["uploaded_docs"] = uploaded_docs
    cand["documents_json"] = dj
    _persist_portal_candidate(token, cand)
    return JSONResponse({"ok": True, "file": entry, "uploaded_docs": uploaded_docs, "progress": get_portal_progress(dj)})


@app.post("/onboarding/portal/{token}/upload/{file_id}/delete")
async def onboarding_portal_delete_upload(token: str, file_id: str) -> JSONResponse:
    cand = _load_portal_candidate(token)
    if not cand:
        return JSONResponse({"ok": False, "error": "Onboarding link is invalid or expired."}, status_code=404)

    dj = dict(cand.get("documents_json") or {}) if isinstance(cand.get("documents_json"), dict) else {}
    uploaded_docs = list(dj.get("uploaded_docs") or []) if isinstance(dj.get("uploaded_docs"), list) else []
    removed = next((f for f in uploaded_docs if isinstance(f, dict) and f.get("id") == file_id), None)
    if not removed:
        return JSONResponse({"ok": False, "error": "File not found."}, status_code=404)

    delete_portal_upload_file(str(removed.get("stored_name") or ""))
    uploaded_docs = [f for f in uploaded_docs if not (isinstance(f, dict) and f.get("id") == file_id)]
    dj["uploaded_docs"] = uploaded_docs
    cand["documents_json"] = dj
    _persist_portal_candidate(token, cand)
    return JSONResponse({"ok": True, "uploaded_docs": uploaded_docs, "progress": get_portal_progress(dj)})


@app.post("/onboarding/portal/{token}/submit")
async def onboarding_portal_submit(request: Request, token: str) -> JSONResponse:
    cand = _load_portal_candidate(token)
    if not cand:
        return JSONResponse({"ok": False, "error": "Onboarding link is invalid or expired."}, status_code=404)

    dj = dict(cand.get("documents_json") or {}) if isinstance(cand.get("documents_json"), dict) else {}
    progress = get_portal_progress(dj)
    if not progress["all_uploads_done"]:
        return JSONResponse(
            {
                "ok": False,
                "error": f"Please upload all {progress['required_uploads_total']} required documents first.",
            },
            status_code=400,
        )
    if not progress["all_signed"]:
        return JSONResponse(
            {
                "ok": False,
                "error": f"Please sign all onboarding documents first ({progress['signed_count']}/{progress['total_docs']} signed).",
            },
            status_code=400,
        )

    payload = await request.json()
    details, missing = validate_submission_details(payload if isinstance(payload, dict) else {})
    if missing:
        return JSONResponse(
            {"ok": False, "error": f"Please fill all required details: {', '.join(missing)}."},
            status_code=400,
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    details["submitted_at"] = now_iso
    dj["intern_submission"] = details
    intern_info = format_intern_info_from_submission(details, existing_info=str(cand.get("intern_info") or ""))
    cand["documents_json"] = dj
    _persist_portal_candidate(
        token,
        cand,
        full_name=details["full_name"],
        email=details["email"],
        intern_info=intern_info,
        status="processing",
    )

    hr_email = str(cand.get("added_by") or "")
    _send_hr_submission_email(
        to_email=hr_email,
        full_name=details["full_name"],
        intern_email=details["email"],
        phone=details["phone"],
        emergency_phone=details["emergency_phone"],
        address=details["address"],
        signed_count=progress["signed_count"],
        uploaded_count=progress["uploaded_count"],
        dashboard_url=f"{str(request.base_url).rstrip('/')}/onboarding",
    )

    return JSONResponse({
        "ok": True,
        "message": "Your onboarding documents and details have been sent to HR successfully!",
        "submitted_at": now_iso,
    })


@app.post("/onboarding/{candidate_id}/verify-activate")
async def onboarding_verify_and_activate(request: Request, candidate_id: str) -> RedirectResponse:
    """HR verifies submitted onboarding documents & details, then moves the intern to Active Interns."""
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/", "Only HR or Admin can verify onboarding submissions.", "error", session=session, refreshed=refreshed
        )

    cand = repo.get_onboarding_candidate(candidate_id)
    if not cand:
        return _redirect_with_flash(
            "/onboarding", "Onboarding candidate not found.", "error", session=session, refreshed=refreshed
        )

    dj = dict(cand.get("documents_json") or {}) if isinstance(cand.get("documents_json"), dict) else {}
    tok = str(cand.get("portal_token") or dj.get("portal_token") or "").strip()
    if tok:
        local_state = load_portal_state(tok)
        if local_state and isinstance(local_state.get("documents_json"), dict):
            dj = dict(local_state["documents_json"])
            if local_state.get("intern_info"):
                cand["intern_info"] = local_state["intern_info"]
            if local_state.get("full_name"):
                cand["full_name"] = local_state["full_name"]
            if local_state.get("email"):
                cand["email"] = local_state["email"]

    progress = get_portal_progress(dj)
    if not progress["submitted"]:
        return _redirect_with_flash(
            "/onboarding",
            "Intern has not completed and submitted their onboarding portal yet.",
            "error",
            session=session,
            refreshed=refreshed,
        )

    dj["hr_verified"] = True
    dj["hr_verified_by"] = session.email
    dj["hr_verified_at"] = datetime.now(timezone.utc).isoformat()
    try:
        updated = repo.sync_onboarding_portal_state(
            candidate_id,
            documents_json=dj,
            full_name=str(cand.get("full_name") or ""),
            email=str(cand.get("email") or ""),
            intern_info=str(cand.get("intern_info") or ""),
            status="active",
        )
        if tok:
            updated.setdefault("id", candidate_id)
            updated.setdefault("full_name", cand.get("full_name", ""))
            updated.setdefault("email", cand.get("email", ""))
            updated.setdefault("intern_info", cand.get("intern_info", ""))
            updated["status"] = "active"
            updated["documents_json"] = dj
            save_portal_state(tok, updated, storage_client=getattr(repo, "client", None))
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            "/onboarding", str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        "/onboarding",
        f'"{cand.get("full_name", "Intern")}" verified and added to Active Interns!',
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.post("/onboarding/{candidate_id}/resubmit")
async def onboarding_resubmit_submit(
    request: Request,
    candidate_id: str,
    full_name: str = Form(""),
    email: str = Form(""),
    doc_notes: str = Form(""),
    document: UploadFile | None = File(None),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/", "Only HR or Admin can resubmit onboarding requests.", "error", session=session, refreshed=refreshed
        )

    new_doc_name: str | None = None
    new_doc_url: str | None = None
    if document and document.filename:
        doc_bytes = await document.read()
        if doc_bytes:
            try:
                new_doc_name, new_doc_url = repo.upload_onboarding_document(
                    filename=document.filename,
                    content=doc_bytes,
                    content_type=document.content_type,
                    folder="onboarding/sent",
                )
            except (CMSValidationError, CMSDatabaseError) as exc:
                return _redirect_with_flash(
                    "/onboarding", str(exc), "error", session=session, refreshed=refreshed
                )

    documents_json = await _parse_onboarding_documents(request, full_name)

    try:
        repo.resubmit_onboarding_candidate(
            candidate_id,
            full_name=full_name,
            email=email,
            doc_notes=doc_notes,
            documents_json=documents_json,
            sent_doc_name=new_doc_name,
            sent_doc_url=new_doc_url,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            "/onboarding", str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        "/onboarding",
        "Updated request resubmitted to Admin for approval!",
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.post("/onboarding/{candidate_id}/approve")
async def onboarding_approve_submit(
    request: Request,
    candidate_id: str,
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    _, is_admin, _ = _get_role_info(session, repo)
    if not is_admin:
        return _redirect_with_flash(
            "/", "Only Admin can approve onboarding requests.", "error", session=session, refreshed=refreshed
        )

    cand = repo.get_onboarding_candidate(candidate_id)
    if not cand:
        return _redirect_with_flash(
            "/approvals", "Onboarding request not found.", "error", session=session, refreshed=refreshed
        )

    email_sent, email_err = _send_onboarding_email(
        to_email=cand.get("email", ""),
        full_name=cand.get("full_name", ""),
        doc_notes=cand.get("doc_notes", ""),
        documents_json=cand.get("documents_json") if isinstance(cand.get("documents_json"), dict) else None,
        doc_name=cand.get("sent_doc_name", ""),
        doc_url=cand.get("sent_doc_url", ""),
    )

    try:
        repo.approve_onboarding_candidate(
            candidate_id,
            reviewed_by=session.email,
            email_sent=email_sent,
        )
    except CMSDatabaseError as exc:
        return _redirect_with_flash(
            "/approvals", str(exc), "error", session=session, refreshed=refreshed
        )

    if email_sent:
        msg = f'Approved! Onboarding document emailed to "{cand.get("email", "")}" and moved to Processing.'
    elif settings.has_smtp:
        msg = f'Approved & moved to Processing (email could not be sent: {email_err}).'
    else:
        msg = f'Approved "{cand.get("full_name", "")}" & moved to Processing. (Configure SMTP_* in .env to auto-email interns.)'
    return _redirect_with_flash(
        "/approvals", msg, "success", session=session, refreshed=refreshed
    )


@app.post("/onboarding/{candidate_id}/reject")
async def onboarding_reject_submit(
    request: Request,
    candidate_id: str,
    feedback: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    _, is_admin, _ = _get_role_info(session, repo)
    if not is_admin:
        return _redirect_with_flash(
            "/", "Only Admin can reject onboarding requests.", "error", session=session, refreshed=refreshed
        )

    try:
        repo.reject_onboarding_candidate(
            candidate_id,
            feedback=feedback or "Please review and update the onboarding document.",
            reviewed_by=session.email,
        )
    except CMSDatabaseError as exc:
        return _redirect_with_flash(
            "/approvals", str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        "/approvals",
        "Request rejected with feedback and sent back to HR.",
        "info",
        session=session,
        refreshed=refreshed,
    )


def _format_intern_profile_info(
    *, phone_number: str = "", internship_type: str = "", role_team: str = "",
    mentor: str = "", joining_date: str = "", notes: str = ""
) -> str:
    fields = [
        ("Phone", phone_number),
        ("Intern Type", internship_type),
        ("Role / Team", role_team),
        ("Mentor / Manager", mentor),
        ("Joining Date", joining_date),
        ("Additional Notes", notes),
    ]
    return "\n".join(f"{label}: {value.strip()}" for label, value in fields if value and value.strip())[:4000]


@app.post("/onboarding/{candidate_id}/upload-signed")
async def onboarding_upload_signed(
    request: Request,
    candidate_id: str,
    phone_number: str = Form(""),
    internship_type: str = Form(""),
    role_team: str = Form(""),
    mentor: str = Form(""),
    joining_date: str = Form(""),
    intern_notes: str = Form(""),
    signed_document: UploadFile = File(...),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/", "Only HR or Admin can upload signed documents.", "error", session=session, refreshed=refreshed
        )

    if not signed_document or not signed_document.filename:
        return _redirect_with_flash(
            "/onboarding", "Please select a signed document file to upload.", "error", session=session, refreshed=refreshed
        )

    content = await signed_document.read()
    try:
        signed_name, signed_url = repo.upload_onboarding_document(
            filename=signed_document.filename,
            content=content,
            content_type=signed_document.content_type,
            folder="onboarding/signed",
        )
        updated = repo.mark_onboarding_active(
            candidate_id,
            signed_doc_name=signed_name,
            signed_doc_url=signed_url,
            intern_info=_format_intern_profile_info(
                phone_number=phone_number,
                internship_type=internship_type,
                role_team=role_team,
                mentor=mentor,
                joining_date=joining_date,
                notes=intern_notes,
            ),
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            "/onboarding", str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        "/onboarding",
        f'Signed document uploaded! "{updated.get("full_name", "Intern")}" is now Active.',
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.post("/onboarding/{candidate_id}/edit-active")
async def onboarding_edit_active_submit(
    request: Request,
    candidate_id: str,
    full_name: str = Form(""),
    email: str = Form(""),
    phone_number: str = Form(""),
    internship_type: str = Form(""),
    role_team: str = Form(""),
    mentor: str = Form(""),
    joining_date: str = Form(""),
    intern_notes: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/", "Only HR or Admin can edit active interns.", "error", session=session, refreshed=refreshed
        )

    try:
        updated = repo.update_active_onboarding_candidate(
            candidate_id,
            full_name=full_name,
            email=email,
            intern_info=_format_intern_profile_info(
                phone_number=phone_number,
                internship_type=internship_type,
                role_team=role_team,
                mentor=mentor,
                joining_date=joining_date,
                notes=intern_notes,
            ),
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            "/onboarding", str(exc), "error", session=session, refreshed=refreshed
        )
    return _redirect_with_flash(
        "/onboarding", f'Active intern "{updated.get("full_name", "Intern")}" updated.',
        "success", session=session, refreshed=refreshed
    )


@app.post("/onboarding/{candidate_id}/delete")
async def onboarding_delete_submit(request: Request, candidate_id: str) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/", "Only HR or Admin can remove onboarding candidates.", "error", session=session, refreshed=refreshed
        )

    try:
        repo.delete_onboarding_candidate(candidate_id)
    except CMSDatabaseError as exc:
        return _redirect_with_flash(
            "/onboarding", str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        "/onboarding", "Candidate removed from onboarding list.", "success", session=session, refreshed=refreshed
    )


# ----------------------------------------------------------------------------
# Employee / Intern Offboarding
# ----------------------------------------------------------------------------
OFFBOARDING_CHECKLIST = [
    ("HR", "verify_intern", "Verify intern details"),
    ("HR", "confirm_last_day", "Confirm last working day"),
    ("HR", "attendance_duration", "Verify attendance and internship duration"),
    ("HR", "exit_documentation", "Complete exit documentation"),
    ("HR", "exit_interview", "Conduct exit interview where applicable"),
    ("Manager / Department", "work_handover", "Confirm work handover"),
    ("Manager / Department", "pending_assignments", "Collect pending assignments"),
    ("Manager / Department", "project_documentation", "Verify project documentation"),
    ("Manager / Department", "responsibilities", "Confirm assigned responsibilities are complete"),
    ("IT", "equipment", "Check company-provided equipment"),
    ("IT", "system_access", "Revoke authorized company system access"),
    ("IT", "accounts", "Deactivate company accounts when appropriate"),
    ("IT", "device_return", "Confirm return of assigned devices"),
    ("Finance", "pending_payments", "Verify pending payments or reimbursements"),
    ("Finance", "obligations", "Check outstanding financial obligations"),
    ("Finance", "final_settlement", "Complete applicable final settlement procedures"),
    ("Final", "mandatory_items", "Verify all mandatory checklist items"),
    ("Final", "department_confirmations", "Obtain required departmental confirmations"),
    ("Final", "final_hr_admin", "Complete final HR/Admin verification"),
]


def _intern_profile_fields(candidate: dict[str, Any]) -> dict[str, str]:
    details: dict[str, str] = {}
    for line in str(candidate.get("intern_info") or "").splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        details[key.strip().lower().replace("_", " ")] = value.strip()
    combined_role = details.get("role / team") or details.get("role") or details.get("position") or ""
    position = details.get("position") or combined_role
    department = details.get("department") or details.get("team") or ""
    if combined_role and not details.get("position") and not department:
        for separator in (" · ", " | ", " — ", " - "):
            if separator in combined_role:
                position, department = [part.strip() for part in combined_role.split(separator, 1)]
                break
    return {
        "full_name": str(candidate.get("full_name") or ""),
        "email": str(candidate.get("email") or ""),
        "phone": details.get("phone", ""),
        "internship_type": details.get("intern type") or details.get("internship type") or "",
        "position": position,
        "department": department,
        "manager": details.get("mentor / manager") or details.get("mentor") or details.get("manager") or "",
        "joining_date": details.get("joining date") or details.get("joined") or "",
        "duration": details.get("internship duration") or details.get("duration") or "",
        "employee_id": str(candidate.get("id") or ""),
    }


def _valid_iso_date(value: str, label: str, *, required: bool = False) -> str | None:
    clean = (value or "").strip()
    if not clean:
        if required:
            raise CMSValidationError(f"{label} is required.")
        return None
    try:
        date.fromisoformat(clean)
    except ValueError as exc:
        raise CMSValidationError(f"Enter a valid {label.lower()}.") from exc
    return clean


def _notify_offboarding_email(to_email: str, subject: str, body: str) -> tuple[bool, str]:
    recipient = (to_email or "").strip()
    if not recipient or not settings.has_smtp:
        return False, "SMTP not configured or recipient missing"
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.smtp_from or settings.smtp_user
    message["To"] = recipient
    message.set_content(body)
    try:
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=20) as server:
                server.login(settings.smtp_user, settings.smtp_pass)
                server.send_message(message)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
                server.starttls()
                server.login(settings.smtp_user, settings.smtp_pass)
                server.send_message(message)
        return True, ""
    except Exception as exc:
        return False, str(exc)


def _notify_admins_of_offboarding(repo: CMSRepository, request_row: dict[str, Any], *, stage: str = "approval") -> None:
    try:
        admins = [user.get("email", "") for user in repo.list_users() if user.get("role") == "admin"]
    except (CMSDatabaseError, CMSSchemaUpgradeNeeded):
        return
    snapshot = request_row.get("intern_snapshot") or {}
    for email in admins:
        _notify_offboarding_email(
            email,
            f"Offboarding {stage}: {snapshot.get('full_name', 'Intern')}",
            f"Offboarding for {snapshot.get('full_name', 'an intern')} needs {stage}.\n"
            f"Last working day: {request_row.get('last_working_day') or 'Not set'}\n"
            "Review it in the F13CMS Offboarding portal.",
        )


@app.get("/offboarding", response_class=HTMLResponse)
def offboarding_page(request: Request, q: str = "", status: str = "", view: str = "active", candidate_id: str = "") -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/", "Only HR or Admin can access Offboarding.", "error", session=session, refreshed=refreshed)

    candidates: list[dict[str, Any]] = []
    requests: list[dict[str, Any]] = []
    error: str | None = None
    try:
        candidates = [row for row in _merge_company_candidates(repo.list_onboarding_candidates()) if row.get("status") == "active"]
        requests = repo.list_offboarding_requests()
    except (CMSValidationError, CMSDatabaseError, CMSSchemaUpgradeNeeded) as exc:
        error = str(exc)

    for candidate in candidates:
        candidate["offboarding_profile"] = _intern_profile_fields(candidate)
    search = (q or "").strip().lower()
    filtered_requests = []
    for item in requests:
        snapshot = item.get("intern_snapshot") or {}
        searchable = " ".join([
            str(snapshot.get("full_name") or ""), str(snapshot.get("email") or ""),
            str(snapshot.get("department") or ""), str(snapshot.get("position") or ""),
            str(item.get("last_working_day") or ""), str(item.get("status") or ""),
        ]).lower()
        if search and search not in searchable:
            continue
        if status and item.get("status") != status:
            continue
        filtered_requests.append(item)
    selected_candidate_id = ""
    if candidate_id:
        selected_candidate = next((row for row in candidates if str(row.get("id")) == candidate_id), None)
        if selected_candidate:
            existing_request = next((row for row in requests if row.get("candidate_id") == candidate_id and row.get("status") != "completed"), None)
            if existing_request:
                return RedirectResponse(url=f"/offboarding/{existing_request['id']}", status_code=303)
            selected_candidate_id = candidate_id

    base_url = str(request.base_url).rstrip("/")
    for item in requests:
        portal = find_offboarding_portal(
            candidate_id=str(item.get("candidate_id") or ""),
            request_id=str(item.get("id") or ""),
        )
        if portal and portal.get("portal_token"):
            tok = str(portal["portal_token"])
            purl = f"{base_url}/offboarding/portal/{tok}"
            snap = item.get("intern_snapshot") or {}
            item["portal_url"] = purl
            item["portal_progress"] = get_offboarding_portal_progress(portal)
            item["gmail_compose_url"] = build_offboarding_gmail_compose_url(
                to_email=str(snap.get("email") or portal.get("email") or ""),
                full_name=str(snap.get("full_name") or portal.get("full_name") or ""),
                portal_url=purl,
                sender_email=settings.gmail_sender_email,
            )
        else:
            item["portal_url"] = ""
            item["portal_progress"] = {"total_docs": 4, "signed_count": 0, "all_signed": False, "submitted": False}
            item["gmail_compose_url"] = ""

    def _is_offboarded(item: dict[str, Any]) -> bool:
        return item.get("status") == "completed" or bool((item.get("portal_progress") or {}).get("certificate_generated"))

    former_requests = [item for item in filtered_requests if _is_offboarded(item)]
    active_requests = [item for item in filtered_requests if not _is_offboarded(item)]

    raw_compose = (request.query_params.get("compose_url") or "").strip()
    pending_compose_url = raw_compose if raw_compose.startswith("https://mail.google.com/") else ""
    pending_compose_to = (request.query_params.get("compose_to") or "").strip()

    counts = {
        "total": len(requests),
        "awaiting_signing": sum(
            not _is_offboarded(item) and not (item.get("portal_progress") or {}).get("submitted")
            for item in requests
        ),
        "handover_or_verify": sum(
            not _is_offboarded(item) and bool((item.get("portal_progress") or {}).get("submitted"))
            for item in requests
        ),
        "pending_admin": sum(item.get("status") == "pending_admin" for item in requests),
        "approved": sum(item.get("status") in {"clearance_in_progress", "final_verification"} for item in requests),
        "clearance": sum(item.get("status") == "clearance_in_progress" for item in requests),
        "departments_pending": sum(clearance.get("status") != "complete" for item in requests for clearance in item.get("clearances", [])),
        "certificates": sum(
            bool((item.get("portal_progress") or {}).get("certificate_generated"))
            or item.get("status") in {"certificate_awaiting_review", "certificate_correction_requested", "certificate_approved", "certificate_sent", "completed"}
            for item in requests
        ),
        "awaiting_review": sum(item.get("status") == "certificate_awaiting_review" for item in requests),
        "sent": sum(
            bool((item.get("portal_progress") or {}).get("certificate_sent"))
            or item.get("status") in {"certificate_sent", "completed"}
            for item in requests
        ),
        "completed": sum(_is_offboarded(item) for item in requests),
    }
    return _render(request, "offboarding.html", {
        "page_title": "Offboard",
        "active_nav": "offboarding",
        "sidebar_categories": _load_sidebar_categories(repo),
        "active_candidates": candidates,
        "selected_candidate_id": selected_candidate_id,
        "offboarding_requests": active_requests,
        "former_requests": former_requests,
        "dashboard_counts": counts,
        "search_query": q,
        "status_filter": status,
        "view": "former" if view == "former" else "active",
        "offboarding_doc_templates": OFFBOARDING_DOC_TEMPLATES,
        "gmail_sender_email": settings.gmail_sender_email,
        "pending_compose_url": pending_compose_url,
        "pending_compose_to": pending_compose_to,
        "error": error,
    }, session=session, repo=repo, refreshed=refreshed)


@app.post("/offboarding/create")
async def offboarding_create_submit(
    request: Request,
    candidate_id: str = Form(""),
    full_name: str = Form(""),
    email: str = Form(""),
    last_working_day: str = Form(""),
    reason: str = Form(""),
    exit_remarks: str = Form(""),
    additional_comments: str = Form(""),
    handover_info: str = Form(""),
    position: str = Form(""),
    department: str = Form(""),
    manager: str = Form(""),
    joining_date: str = Form(""),
    internship_duration: str = Form(""),
    submit_mode: str = Form("send_link"),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/", "Only HR or Admin can start offboarding.", "error", session=session, refreshed=refreshed)
    try:
        candidate = repo.get_onboarding_candidate(candidate_id)
        if not candidate or candidate.get("status") != "active":
            raise CMSValidationError("Select an active intern to start offboarding.")
        final_day = _valid_iso_date(last_working_day, "Last working day", required=False)
        profile = _intern_profile_fields(candidate)
        clean_name = (full_name or profile["full_name"]).strip()
        clean_email = (email or profile["email"]).strip().lower()
        if not clean_name or not clean_email or "@" not in clean_email:
            raise CMSValidationError("Please enter a valid intern name and email address.")
        profile.update({
            "full_name": clean_name,
            "email": clean_email,
            "position": (position or profile["position"] or "Intern").strip(),
            "department": (department or profile["department"]).strip(),
            "manager": (manager or profile["manager"]).strip(),
            "joining_date": _valid_iso_date(joining_date or profile["joining_date"], "Joining date") or profile["joining_date"] or "",
            "duration": (internship_duration or profile["duration"]).strip(),
        })
        state = "pending_admin" if submit_mode == "submit" else "draft"
        payload = {
            "candidate_id": candidate_id,
            "intern_snapshot": profile,
            "last_working_day": final_day,
            "reason": (reason or "Offboarding signing documents sent").strip()[:4000],
            "exit_remarks": (exit_remarks or "").strip()[:4000],
            "additional_comments": (additional_comments or "").strip()[:4000],
            "handover_info": (handover_info or "").strip()[:4000],
            "status": state,
            "requested_by": session.email,
            "submitted_at": datetime.now(timezone.utc).isoformat() if submit_mode == "submit" else None,
        }
        created = repo.create_offboarding_request(payload)
        repo.add_offboarding_audit(created["id"], session.email, "draft_created" if state == "draft" else "submitted_to_admin")
        if state == "pending_admin":
            repo.add_offboarding_approval(created["id"], "submitted", session.email)
            _notify_admins_of_offboarding(repo, created)

        form = await request.form()
        selected_keys: list[str] = []
        edited_bodies: dict[str, str] = {}
        for tmpl in OFFBOARDING_DOC_TEMPLATES:
            k = tmpl["key"]
            if form.get(f"doc_select_{k}"):
                selected_keys.append(k)
            body_val = form.get(f"doc_body_{k}")
            if isinstance(body_val, str) and body_val.strip():
                edited_bodies[k] = body_val
        if not selected_keys:
            selected_keys = [tmpl["key"] for tmpl in OFFBOARDING_DOC_TEMPLATES]

        portal_profile = dict(profile)
        portal_profile["last_working_day"] = final_day or ""
        portal_state = create_or_get_offboarding_portal(
            candidate_id=candidate_id,
            request_id=str(created["id"]),
            profile=portal_profile,
            selected_keys=selected_keys,
            edited_bodies=edited_bodies,
        )
        portal_token = str(portal_state.get("portal_token") or "")
        portal_url = f"{str(request.base_url).rstrip('/')}/offboarding/portal/{portal_token}"
        if submit_mode in {"submit", "send_link"}:
            email_sent, _ = send_offboarding_signing_email(
                to_email=clean_email,
                full_name=clean_name,
                portal_url=portal_url,
                note=(reason or "").strip(),
            )
            if email_sent:
                sender = settings.smtp_from or settings.smtp_user or settings.gmail_sender_email
                return _redirect_with_flash(
                    f"/offboarding/{created['id']}",
                    f"Offboarding signing link & documents emailed from {sender} to {clean_email}.",
                    "success",
                    session=session,
                    refreshed=refreshed,
                )
            compose_url = build_offboarding_gmail_compose_url(
                to_email=clean_email,
                full_name=clean_name,
                portal_url=portal_url,
                note=(reason or "").strip(),
                sender_email=settings.gmail_sender_email,
            )
            return _redirect_with_flash(
                f"/offboarding/{created['id']}?compose_url={quote(compose_url, safe='')}&compose_to={quote(clean_email, safe='')}",
                f"Offboarding portal link created! Click 'Send via Gmail ({settings.gmail_sender_email})' to send the signing documents to {clean_email}.",
                "warning",
                session=session,
                refreshed=refreshed,
            )

        return _redirect_with_flash(f"/offboarding/{created['id']}", "Offboarding draft saved.", "success", session=session, refreshed=refreshed)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash("/offboarding", str(exc), "error", session=session, refreshed=refreshed)


@app.get("/offboarding/{request_id}", response_class=HTMLResponse)
def offboarding_detail_page(request: Request, request_id: str) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/", "Only HR or Admin can access Offboarding.", "error", session=session, refreshed=refreshed)
    try:
        record = repo.get_offboarding_bundle(request_id)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _render(request, "offboarding_detail.html", {"page_title": "Offboarding", "active_nav": "offboarding", "record": None, "error": str(exc)}, session=session, repo=repo, refreshed=refreshed)
    if not record:
        raise HTTPException(status_code=404, detail="Offboarding request not found.")
    snap = record.get("intern_snapshot") or {}
    snap_with_lwd = dict(snap)
    snap_with_lwd["last_working_day"] = record.get("last_working_day") or ""
    portal_state = create_or_get_offboarding_portal(
        candidate_id=str(record.get("candidate_id") or ""),
        request_id=request_id,
        profile=snap_with_lwd,
    )
    portal_token = str(portal_state.get("portal_token") or "")
    base_url = str(request.base_url).rstrip("/")
    portal_url = f"{base_url}/offboarding/portal/{portal_token}" if portal_token else ""
    portal_progress = get_offboarding_portal_progress(portal_state)
    gmail_compose_url = (
        build_offboarding_gmail_compose_url(
            to_email=str(snap.get("email") or ""),
            full_name=str(snap.get("full_name") or ""),
            portal_url=portal_url,
            note=str(record.get("reason") or ""),
            sender_email=settings.gmail_sender_email,
        )
        if portal_url
        else ""
    )
    raw_compose = (request.query_params.get("compose_url") or "").strip()
    pending_compose_url = raw_compose if raw_compose.startswith("https://mail.google.com/") else ""
    pending_compose_to = (request.query_params.get("compose_to") or "").strip()

    return _render(request, "offboarding_detail.html", {
        "page_title": f"Offboard · {snap.get('full_name', 'Intern')}",
        "active_nav": "offboarding",
        "record": record,
        "portal_state": portal_state,
        "portal_url": portal_url,
        "portal_progress": portal_progress,
        "gmail_compose_url": gmail_compose_url,
        "gmail_sender_email": settings.gmail_sender_email,
        "pending_compose_url": pending_compose_url,
        "pending_compose_to": pending_compose_to,
        "is_admin_user": role == "admin",
        "can_manage_offboarding": role in {"admin", "hr"} or bool(perms.get("can_manage_staff")),
        "error": None,
    }, session=session, repo=repo, refreshed=refreshed)


@app.post("/offboarding/{request_id}/update")
async def offboarding_update_submit(
    request: Request,
    request_id: str,
    last_working_day: str = Form(""),
    reason: str = Form(""),
    exit_remarks: str = Form(""),
    additional_comments: str = Form(""),
    handover_info: str = Form(""),
    position: str = Form(""),
    department: str = Form(""),
    manager: str = Form(""),
    joining_date: str = Form(""),
    internship_duration: str = Form(""),
    submit_mode: str = Form("save"),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/", "Only HR or Admin can update offboarding.", "error", session=session, refreshed=refreshed)
    try:
        current = repo.get_offboarding_request(request_id)
        if not current or current.get("status") not in {"draft", "needs_hr_revision"}:
            raise CMSValidationError("This offboarding request is no longer editable by HR.")
        final_day = _valid_iso_date(last_working_day, "Last working day", required=submit_mode == "submit")
        if submit_mode == "submit" and not (reason or "").strip():
            raise CMSValidationError("Offboarding reason is required before submitting to Admin.")
        profile = dict(current.get("intern_snapshot") or {})
        profile.update({
            "position": (position or "").strip(),
            "department": (department or "").strip(),
            "manager": (manager or "").strip(),
            "joining_date": _valid_iso_date(joining_date, "Joining date") or "",
            "duration": (internship_duration or "").strip(),
        })
        if submit_mode == "submit" and not (profile["position"] and profile["joining_date"]):
            raise CMSValidationError("Position and joining date are required before submitting.")
        state = "pending_admin" if submit_mode == "submit" else current["status"]
        updated = repo.update_offboarding_request(request_id, {
            "intern_snapshot": profile, "last_working_day": final_day,
            "reason": (reason or "").strip(), "exit_remarks": (exit_remarks or "").strip(),
            "additional_comments": (additional_comments or "").strip(),
            "handover_info": (handover_info or "").strip(), "status": state,
            "submitted_at": datetime.now(timezone.utc).isoformat() if submit_mode == "submit" else current.get("submitted_at"),
            "admin_feedback": "" if submit_mode == "submit" else current.get("admin_feedback", ""),
        })
        action = "resubmitted" if submit_mode == "submit" and current.get("status") == "needs_hr_revision" else "submitted" if submit_mode == "submit" else "draft_updated"
        repo.add_offboarding_audit(request_id, session.email, action)
        if submit_mode == "submit":
            repo.add_offboarding_approval(request_id, action, session.email)
            _notify_admins_of_offboarding(repo, updated)
        return _redirect_with_flash(f"/offboarding/{request_id}", "Request resubmitted to Admin." if submit_mode == "submit" else "Draft updated.", "success", session=session, refreshed=refreshed)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{request_id}", str(exc), "error", session=session, refreshed=refreshed)


@app.post("/offboarding/{request_id}/approve")
async def offboarding_approve_submit(request: Request, request_id: str, comments: str = Form("")) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    role, _, _ = _get_access(session, repo)
    if role != "admin":
        return _redirect_with_flash("/offboarding", "Only Admin can approve offboarding requests.", "error", session=session, refreshed=refreshed)
    try:
        record = repo.get_offboarding_request(request_id)
        if not record or record.get("status") != "pending_admin":
            raise CMSValidationError("This request is not waiting for Admin approval.")
        tasks = [{"department": department, "task_key": key, "task_label": label} for department, key, label in OFFBOARDING_CHECKLIST]
        repo.start_offboarding_clearance(request_id, tasks)
        repo.update_offboarding_request(request_id, {
            "status": "clearance_in_progress", "approved_by": session.email,
            "approved_at": datetime.now(timezone.utc).isoformat(), "admin_feedback": "",
        })
        repo.add_offboarding_approval(request_id, "approved", session.email, comments.strip())
        repo.add_offboarding_audit(request_id, session.email, "admin_approved", {"comments": comments.strip()})
        owner_email = record.get("requested_by") or ""
        _notify_offboarding_email(owner_email, "Offboarding approved", f"Admin approved the offboarding request for {(record.get('intern_snapshot') or {}).get('full_name', 'the intern')}. The clearance checklist is now open.")
        return _redirect_with_flash(f"/offboarding/{request_id}", "Approved. The clearance checklist is ready.", "success", session=session, refreshed=refreshed)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{request_id}", str(exc), "error", session=session, refreshed=refreshed)


@app.post("/offboarding/{request_id}/reject")
async def offboarding_reject_submit(request: Request, request_id: str, feedback: str = Form("")) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    role, _, _ = _get_access(session, repo)
    if role != "admin":
        return _redirect_with_flash("/offboarding", "Only Admin can return an offboarding request.", "error", session=session, refreshed=refreshed)
    try:
        record = repo.get_offboarding_request(request_id)
        if not record or record.get("status") != "pending_admin":
            raise CMSValidationError("This request is not waiting for Admin review.")
        if not (feedback or "").strip():
            raise CMSValidationError("Admin feedback is required when returning a request to HR.")
        repo.update_offboarding_request(request_id, {"status": "needs_hr_revision", "admin_feedback": feedback.strip()[:4000]})
        repo.add_offboarding_approval(request_id, "rejected", session.email, feedback.strip())
        repo.add_offboarding_audit(request_id, session.email, "admin_returned_for_revision", {"feedback": feedback.strip()})
        _notify_offboarding_email(record.get("requested_by", ""), "Offboarding request requires changes", f"Admin returned the offboarding request for {(record.get('intern_snapshot') or {}).get('full_name', 'the intern')}.\n\nFeedback: {feedback.strip()}")
        return _redirect_with_flash(f"/offboarding/{request_id}", "Request returned to HR with feedback.", "info", session=session, refreshed=refreshed)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{request_id}", str(exc), "error", session=session, refreshed=refreshed)


@app.post("/offboarding/{request_id}/checklist/{item_id}")
async def offboarding_checklist_update_submit(
    request: Request, request_id: str, item_id: str,
    status: str = Form("pending"), assigned_to: str = Form(""), comments: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/offboarding", "Only HR or Admin can update clearance tasks.", "error", session=session, refreshed=refreshed)
    if status not in {"pending", "in_progress", "complete"}:
        return _redirect_with_flash(f"/offboarding/{request_id}", "Invalid clearance status.", "error", session=session, refreshed=refreshed)
    try:
        record = repo.get_offboarding_request(request_id)
        if not record or record.get("status") not in {"clearance_in_progress", "final_verification"}:
            raise CMSValidationError("Clearance checklist is not editable in this stage.")
        existing_tasks = repo.list_offboarding_checklists(request_id)
        if not any(item.get("id") == item_id for item in existing_tasks):
            raise CMSValidationError("Checklist item does not belong to this request.")
        item = repo.update_offboarding_checklist(item_id, status=status, assigned_to=assigned_to, comments=comments, completed_by=session.email)
        remaining = [task for task in repo.list_offboarding_checklists(request_id) if task.get("status") != "complete"]
        if not remaining and record.get("status") == "clearance_in_progress":
            repo.update_offboarding_request(request_id, {"status": "final_verification"})
            repo.add_offboarding_audit(request_id, session.email, "clearance_completed")
            _notify_offboarding_email(record.get("requested_by", ""), "Offboarding clearances complete", f"All clearance tasks are complete for {(record.get('intern_snapshot') or {}).get('full_name', 'the intern')}. Final Admin verification is pending.")
            _notify_admins_of_offboarding(repo, record, stage="final verification")
        else:
            repo.add_offboarding_audit(request_id, session.email, "checklist_updated", {"task": item.get("task_label"), "status": status})
        return _redirect_with_flash(f"/offboarding/{request_id}", "Clearance task updated.", "success", session=session, refreshed=refreshed)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{request_id}", str(exc), "error", session=session, refreshed=refreshed)


@app.post("/offboarding/{request_id}/exit-interview")
async def offboarding_exit_interview_submit(
    request: Request, request_id: str,
    scheduled_at: str = Form(""), interviewer: str = Form(""),
    status: str = Form("not_scheduled"), notes: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/offboarding", "Only HR or Admin can update exit interviews.", "error", session=session, refreshed=refreshed)
    if status not in {"not_scheduled", "scheduled", "complete", "not_applicable"}:
        return _redirect_with_flash(f"/offboarding/{request_id}", "Invalid exit interview status.", "error", session=session, refreshed=refreshed)
    try:
        record = repo.get_offboarding_request(request_id)
        if not record or record.get("status") != "clearance_in_progress":
            raise CMSValidationError("Exit interview can only be updated while clearance is in progress.")
        scheduled_value: str | None = None
        if scheduled_at.strip():
            try:
                parsed = datetime.fromisoformat(scheduled_at.strip())
                scheduled_value = (parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)).isoformat()
            except ValueError as exc:
                raise CMSValidationError("Enter a valid exit interview date and time.") from exc
        exit_record = repo.save_offboarding_exit_interview(request_id, {
            "scheduled_at": scheduled_value,
            "interviewer": interviewer.strip()[:180],
            "status": status,
            "notes": notes.strip()[:4000],
            "completed_at": datetime.now(timezone.utc).isoformat() if status in {"complete", "not_applicable"} else None,
        })
        interview_task = next((item for item in repo.list_offboarding_checklists(request_id) if item.get("task_key") == "exit_interview"), None)
        if interview_task:
            mapped = "complete" if status in {"complete", "not_applicable"} else "in_progress" if status == "scheduled" else "pending"
            repo.update_offboarding_checklist(interview_task["id"], status=mapped, assigned_to=interviewer, comments=notes, completed_by=session.email)
        tasks = repo.list_offboarding_checklists(request_id)
        if tasks and all(task.get("status") == "complete" for task in tasks):
            repo.update_offboarding_request(request_id, {"status": "final_verification"})
            repo.add_offboarding_audit(request_id, session.email, "clearance_completed")
            _notify_offboarding_email(record.get("requested_by", ""), "Offboarding clearances complete", f"All clearance tasks are complete for {(record.get('intern_snapshot') or {}).get('full_name', 'the intern')}. Final Admin verification is pending.")
            _notify_admins_of_offboarding(repo, record, stage="final verification")
        else:
            repo.add_offboarding_audit(request_id, session.email, "exit_interview_updated", {"status": status, "interviewer": interviewer.strip()})
        return _redirect_with_flash(f"/offboarding/{request_id}", "Exit interview updated.", "success", session=session, refreshed=refreshed)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{request_id}", str(exc), "error", session=session, refreshed=refreshed)


def _certificate_data_for_request(record: dict[str, Any], reference_id: str, issue_date: str) -> dict[str, Any]:
    snapshot = dict(record.get("intern_snapshot") or {})
    return {
        "intern_name": snapshot.get("full_name", ""),
        "position": snapshot.get("position", ""),
        "department": snapshot.get("department", ""),
        "start_date": snapshot.get("joining_date", ""),
        "completion_date": record.get("last_working_day", ""),
        "duration": snapshot.get("duration", ""),
        "issue_date": issue_date,
        "reference_id": reference_id,
        "signatory_name": "Kartik Kharbanda",
        "signatory_title": "Co-founder & Director",
    }


def _collect_existing_certificate_ids(repo: Any) -> set[str]:
    existing: set[str] = set()
    try:
        for item in list_all_offboarding_portals():
            ref = str((item.get("certificate_info") or {}).get("reference_id") or "").strip()
            if ref:
                existing.add(ref.upper())
    except Exception:
        pass
    try:
        if repo and getattr(repo, "client", None):
            rows = repo.client.table("offboarding_certificates").select("reference_id").execute().data or []
            for row in rows:
                ref = str((row or {}).get("reference_id") or "").strip()
                if ref:
                    existing.add(ref.upper())
    except Exception:
        pass
    return existing


def _allocate_unique_certificate_id(repo: Any, year: int | None = None) -> str:
    return generate_unique_certificate_id(_collect_existing_certificate_ids(repo), year=year)


@app.post("/offboarding/{request_id}/generate-certificate")
async def offboarding_generate_certificate_submit(request: Request, request_id: str) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    role, _, _ = _get_access(session, repo)
    if role != "admin":
        return _redirect_with_flash("/offboarding", "Only Admin can perform final verification and generate the certificate.", "error", session=session, refreshed=refreshed)
    try:
        record = repo.get_offboarding_bundle(request_id)
        if not record or record.get("status") != "final_verification":
            raise CMSValidationError("All required clearances must be complete before certificate generation.")
        if any(item.get("status") != "complete" for item in record.get("checklists", [])):
            raise CMSValidationError("All mandatory checklist items must be complete.")
        snapshot = record.get("intern_snapshot") or {}
        if not snapshot.get("full_name") or not snapshot.get("position") or not snapshot.get("joining_date") or not record.get("last_working_day"):
            raise CMSValidationError("Intern name, position, joining date and last working day are required for certificate generation.")
        cert = record.get("certificate")
        if cert and cert.get("status") != "correction_requested":
            raise CMSValidationError("A certificate has already been generated and is awaiting review.")
        reference_id = cert.get("reference_id") if cert else _allocate_unique_certificate_id(repo)
        version_number = int(cert.get("current_version", 0)) + 1 if cert else 1
        data = _certificate_data_for_request(record, reference_id, date.today().isoformat())
        data["verification_url"] = f"{str(request.base_url).rstrip('/')}/verify/{reference_id}"
        pdf_bytes = build_completion_certificate(data)
        storage_path = f"{request_id}/{reference_id}-v{version_number}.pdf"
        repo.upload_offboarding_certificate(storage_path, pdf_bytes)
        repo.update_offboarding_request(request_id, {
            "final_verified_by": session.email,
            "final_verified_at": datetime.now(timezone.utc).isoformat(),
        })
        if cert:
            repo.add_certificate_version(cert["id"], version_number, storage_path, data, session.email, cert.get("review_comments", ""))
            repo.update_offboarding_request(request_id, {"status": "certificate_awaiting_review"})
        else:
            repo.create_offboarding_certificate(request_id, reference_id, storage_path, data, session.email)
        repo.add_offboarding_audit(request_id, session.email, "certificate_generated", {"reference_id": reference_id, "version": version_number})
        _notify_offboarding_email(record.get("requested_by", ""), "Internship certificate ready for HR review", f"The completion certificate for {snapshot.get('full_name', 'the intern')} is ready in F13CMS Offboarding.")
        return _redirect_with_flash(f"/offboarding/{request_id}", f"Certificate {reference_id} generated for HR review.", "success", session=session, refreshed=refreshed)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{request_id}", str(exc), "error", session=session, refreshed=refreshed)


@app.post("/offboarding/{request_id}/certificate/correction")
async def offboarding_certificate_correction_submit(
    request: Request, request_id: str,
    comments: str = Form(""), position: str = Form(""), department: str = Form(""),
    joining_date: str = Form(""), last_working_day: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/offboarding", "Only HR or Admin can request certificate changes.", "error", session=session, refreshed=refreshed)
    try:
        record = repo.get_offboarding_bundle(request_id)
        cert = record.get("certificate") if record else None
        if not cert or cert.get("status") not in {"awaiting_hr_review", "correction_requested"}:
            raise CMSValidationError("This certificate is not available for correction.")
        if not (comments or "").strip():
            raise CMSValidationError("Add a correction note before requesting a new certificate version.")
        start = _valid_iso_date(joining_date, "Joining date", required=True)
        end = _valid_iso_date(last_working_day, "Last working day", required=True)
        snapshot = dict(record.get("intern_snapshot") or {})
        snapshot.update({"position": position.strip(), "department": department.strip(), "joining_date": start})
        repo.update_offboarding_request(request_id, {"intern_snapshot": snapshot, "last_working_day": end, "status": "final_verification"})
        repo.update_offboarding_certificate(cert["id"], {"status": "correction_requested", "reviewed_by": session.email, "reviewed_at": datetime.now(timezone.utc).isoformat(), "review_comments": comments.strip()[:4000]})
        repo.add_offboarding_audit(request_id, session.email, "certificate_correction_requested", {"comments": comments.strip()})
        return _redirect_with_flash(f"/offboarding/{request_id}", "Correction request sent to Admin for a new certificate version.", "info", session=session, refreshed=refreshed)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{request_id}", str(exc), "error", session=session, refreshed=refreshed)


@app.post("/offboarding/{request_id}/certificate/approve")
async def offboarding_certificate_approve_submit(request: Request, request_id: str) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/offboarding", "Only HR or Admin can approve a certificate.", "error", session=session, refreshed=refreshed)
    try:
        record = repo.get_offboarding_bundle(request_id)
        cert = record.get("certificate") if record else None
        if not cert or cert.get("status") != "awaiting_hr_review":
            raise CMSValidationError("Certificate is not awaiting HR review.")
        repo.update_offboarding_certificate(cert["id"], {"status": "approved", "reviewed_by": session.email, "reviewed_at": datetime.now(timezone.utc).isoformat(), "review_comments": ""})
        repo.update_offboarding_request(request_id, {"status": "certificate_approved"})
        repo.add_offboarding_audit(request_id, session.email, "certificate_approved")
        return _redirect_with_flash(f"/offboarding/{request_id}", "Certificate approved. HR can send it to the intern.", "success", session=session, refreshed=refreshed)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{request_id}", str(exc), "error", session=session, refreshed=refreshed)


@app.post("/offboarding/{request_id}/certificate/send")
async def offboarding_certificate_send_submit(request: Request, request_id: str) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/offboarding", "Only HR or Admin can send the certificate.", "error", session=session, refreshed=refreshed)
    try:
        record = repo.get_offboarding_bundle(request_id)
        cert = record.get("certificate") if record else None
        if not record or not cert or cert.get("status") != "approved":
            raise CMSValidationError("HR must approve the certificate before sending it.")
        recipient = str((record.get("intern_snapshot") or {}).get("email") or "").strip()
        if not recipient:
            raise CMSValidationError("Original intern email is missing from the record.")
        version = next((item for item in record.get("certificate_versions", []) if item.get("version_number") == cert.get("current_version")), None)
        if not version:
            raise CMSValidationError("Certificate file version is missing.")
        if not repo.claim_certificate_email_send(cert["id"]):
            raise CMSValidationError("Certificate was already sent or another delivery attempt is running.")
        attempted_at = datetime.now(timezone.utc).isoformat()
        try:
            pdf_bytes = repo.download_offboarding_certificate(version["storage_path"])
            if not settings.has_smtp:
                raise CMSValidationError("SMTP is not configured. Set SMTP_HOST, SMTP_USER, SMTP_PASS and SMTP_FROM to send certificates.")
            message = EmailMessage()
            message["Subject"] = "Internship Completion Certificate — F13 Technologies"
            message["From"] = settings.smtp_from or settings.smtp_user
            message["To"] = recipient
            intern_name = (record.get("intern_snapshot") or {}).get("full_name", "Intern")
            message.set_content(
                f"Hi {intern_name},\n\nCongratulations on completing your internship at F13 Technologies. "
                "Thank you for your contribution. Your completion certificate is attached.\n\n"
                "For any questions, please contact the F13 HR team.\n\nBest regards,\nF13 HR Team"
            )
            message.add_attachment(pdf_bytes, maintype="application", subtype="pdf", filename=f"{cert['reference_id']}.pdf")
            if settings.smtp_port == 465:
                with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=20) as server:
                    server.login(settings.smtp_user, settings.smtp_pass)
                    server.send_message(message)
            else:
                with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
                    server.starttls()
                    server.login(settings.smtp_user, settings.smtp_pass)
                    server.send_message(message)
        except Exception as exc:
            error_text = str(exc)
            try:
                repo.add_offboarding_email_log({"request_id": request_id, "certificate_id": cert["id"], "version_id": version["id"], "to_email": recipient, "status": "failed", "error_message": error_text[:4000], "actor_email": session.email, "attempted_at": attempted_at})
                repo.update_offboarding_certificate(cert["id"], {"delivery_status": "failed", "last_email_error": error_text[:4000]})
                repo.add_offboarding_audit(request_id, session.email, "certificate_email_failed", {"error": error_text[:1000]})
            except CMSDatabaseError:
                pass
            _notify_offboarding_email(record.get("requested_by", ""), "Certificate email failed", f"Certificate email for {(record.get('intern_snapshot') or {}).get('full_name', 'the intern')} failed. Open F13CMS Offboarding to review the error and retry.")
            raise CMSValidationError(f"Certificate email failed. You can retry after fixing the issue: {error_text}") from exc
        sent_at = datetime.now(timezone.utc).isoformat()
        repo.mark_offboarding_certificate_sent(request_id, cert["id"], sent_at)
        try:
            repo.add_offboarding_email_log({"request_id": request_id, "certificate_id": cert["id"], "version_id": version["id"], "to_email": recipient, "status": "sent", "actor_email": session.email, "attempted_at": attempted_at, "sent_at": sent_at})
        except CMSDatabaseError:
            pass
        return _redirect_with_flash(f"/offboarding/{request_id}", f"Certificate sent to {recipient}.", "success", session=session, refreshed=refreshed)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{request_id}", str(exc), "error", session=session, refreshed=refreshed)


@app.post("/offboarding/{request_id}/complete")
async def offboarding_complete_submit(request: Request, request_id: str) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/offboarding", "Only HR or Admin can complete offboarding.", "error", session=session, refreshed=refreshed)
    try:
        record = repo.get_offboarding_request(request_id)
        if not record or record.get("status") != "certificate_sent":
            raise CMSValidationError("The certificate must be sent before offboarding can be completed.")
        repo.complete_offboarding(request_id, session.email)
        _notify_offboarding_email(record.get("requested_by", ""), "Offboarding completed", f"Offboarding for {(record.get('intern_snapshot') or {}).get('full_name', 'the intern')} is complete. The historical record is available under Former Interns.")
        return _redirect_with_flash("/offboarding", "Offboarding completed. The intern is now in Former Interns.", "success", session=session, refreshed=refreshed)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{request_id}", str(exc), "error", session=session, refreshed=refreshed)


@app.get("/offboarding/{request_id}/certificate/{version_number}/{mode}")
def offboarding_certificate_file(request: Request, request_id: str, version_number: int, mode: str) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        raise HTTPException(status_code=403, detail="Only HR or Admin can access certificates.")
    if mode not in {"preview", "download"}:
        raise HTTPException(status_code=404, detail="Unknown certificate action.")
    try:
        record = repo.get_offboarding_bundle(request_id)
        if not record or not record.get("certificate"):
            raise HTTPException(status_code=404, detail="Certificate not found.")
        version = next((item for item in record.get("certificate_versions", []) if int(item.get("version_number", 0)) == version_number), None)
        if not version:
            raise HTTPException(status_code=404, detail="Certificate version not found.")
        content = repo.download_offboarding_certificate(version["storage_path"])
    except CMSDatabaseError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    snapshot = record.get("intern_snapshot") or {}
    disposition = "inline" if mode == "preview" else "attachment"
    filename = f"{record['certificate']['reference_id']}-v{version_number}.pdf"
    return Response(content=content, media_type="application/pdf", headers={"Content-Disposition": f'{disposition}; filename="{filename}"'})


@app.post("/offboarding/{request_id}/send-signing-link")
async def offboarding_send_signing_link(request: Request, request_id: str) -> RedirectResponse:
    """Send or resend the offboarding 4-document signing portal link to the intern."""
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/", "Only HR or Admin can send offboarding links.", "error", session=session, refreshed=refreshed)

    record = repo.get_offboarding_bundle(request_id)
    if not record:
        return _redirect_with_flash("/offboarding", "Offboarding request not found.", "error", session=session, refreshed=refreshed)

    snap = dict(record.get("intern_snapshot") or {})
    snap["last_working_day"] = record.get("last_working_day") or ""
    portal_state = create_or_get_offboarding_portal(
        candidate_id=str(record.get("candidate_id") or ""),
        request_id=request_id,
        profile=snap,
    )
    token = str(portal_state.get("portal_token") or "")
    portal_url = f"{str(request.base_url).rstrip('/')}/offboarding/portal/{token}"
    to_email = str(snap.get("email") or "").strip()
    full_name = str(snap.get("full_name") or "Intern").strip()

    email_sent, _ = send_offboarding_signing_email(
        to_email=to_email,
        full_name=full_name,
        portal_url=portal_url,
        note=str(record.get("reason") or ""),
    )
    if email_sent:
        sender = settings.smtp_from or settings.smtp_user or settings.gmail_sender_email
        return _redirect_with_flash(
            f"/offboarding/{request_id}",
            f"Offboarding signing link & 4 documents emailed from {sender} to {to_email}.",
            "success",
            session=session,
            refreshed=refreshed,
        )
    compose_url = build_offboarding_gmail_compose_url(
        to_email=to_email,
        full_name=full_name,
        portal_url=portal_url,
        note=str(record.get("reason") or ""),
        sender_email=settings.gmail_sender_email,
    )
    return _redirect_with_flash(
        f"/offboarding/{request_id}?compose_url={quote(compose_url, safe='')}&compose_to={quote(to_email, safe='')}",
        f"Offboarding signing link ready! Click 'Send via Gmail ({settings.gmail_sender_email})' to send it to {to_email}.",
        "warning",
        session=session,
        refreshed=refreshed,
    )


@app.post("/offboarding/{request_id}/confirm-handover")
async def offboarding_confirm_handover(
    request: Request,
    request_id: str,
    handover_notes: str = Form(""),
) -> RedirectResponse:
    """Confirm that the intern has completed handover before HR verification."""
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    access_role, perms, _ = _get_access(session, repo)
    if not (access_role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/offboarding", "Only HR or Admin can confirm handover.", "error", session=session, refreshed=refreshed)

    record = repo.get_offboarding_bundle(request_id)
    if not record:
        return _redirect_with_flash("/offboarding", "Offboarding request not found.", "error", session=session, refreshed=refreshed)

    snap = dict(record.get("intern_snapshot") or {})
    snap["last_working_day"] = record.get("last_working_day") or date.today().isoformat()
    portal_state = create_or_get_offboarding_portal(
        candidate_id=str(record.get("candidate_id") or ""),
        request_id=request_id,
        profile=snap,
    )
    token = str(portal_state.get("portal_token") or "")
    notes = " ".join((handover_notes or "").split()).strip()
    portal_state["handover_confirmed"] = True
    portal_state["handover_confirmed_by"] = session.email
    portal_state["handover_confirmed_at"] = datetime.now(timezone.utc).isoformat()
    if notes:
        portal_state["handover_notes"] = notes
    save_offboarding_portal_state(token, portal_state)

    if notes:
        try:
            repo.update_offboarding_request(request_id, {"handover_info": notes})
        except Exception:
            pass
    try:
        repo.add_offboarding_audit(request_id, session.email, "handover_confirmed", {"notes": notes})
    except Exception:
        pass
    return _redirect_with_flash(
        f"/offboarding/{request_id}",
        "Handover marked as given. You can now verify the submitted documents.",
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.post("/offboarding/{request_id}/verify-documents")
async def offboarding_verify_documents(request: Request, request_id: str) -> RedirectResponse:
    """Verify the intern's signed offboarding documents before certificate generation."""
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    access_role, perms, _ = _get_access(session, repo)
    if not (access_role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/offboarding", "Only HR or Admin can verify offboarding documents.", "error", session=session, refreshed=refreshed)

    record = repo.get_offboarding_bundle(request_id)
    if not record:
        return _redirect_with_flash("/offboarding", "Offboarding request not found.", "error", session=session, refreshed=refreshed)

    snap = dict(record.get("intern_snapshot") or {})
    snap["last_working_day"] = record.get("last_working_day") or date.today().isoformat()
    portal_state = create_or_get_offboarding_portal(
        candidate_id=str(record.get("candidate_id") or ""),
        request_id=request_id,
        profile=snap,
    )
    progress = get_offboarding_portal_progress(portal_state)
    if not (progress["submitted"] or progress["all_signed"]):
        return _redirect_with_flash(
            f"/offboarding/{request_id}",
            "Candidate has not signed and submitted the offboarding document yet.",
            "error",
            session=session,
            refreshed=refreshed,
        )
    if not progress["handover_confirmed"]:
        return _redirect_with_flash(
            f"/offboarding/{request_id}",
            "Confirm handover given before verifying documents.",
            "error",
            session=session,
            refreshed=refreshed,
        )

    token = str(portal_state.get("portal_token") or "")
    portal_state["hr_verified"] = True
    portal_state["hr_verified_by"] = session.email
    portal_state["hr_verified_at"] = datetime.now(timezone.utc).isoformat()
    save_offboarding_portal_state(token, portal_state)
    try:
        repo.add_offboarding_audit(request_id, session.email, "hr_verified_documents", {})
    except Exception:
        pass
    return _redirect_with_flash(
        f"/offboarding/{request_id}",
        "Documents verified! Review candidate details below to generate the certificate.",
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.post("/offboarding/{request_id}/verify-and-generate-certificate")
async def offboarding_verify_and_generate_certificate(
    request: Request,
    request_id: str,
    full_name: str = Form(""),
    role: str = Form(""),
    start_date: str = Form(""),
    end_date: str = Form(""),
) -> RedirectResponse:
    """HR verifies the candidate's signed offboarding document and generates their Certificate of Completion."""
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    access_role, perms, _ = _get_access(session, repo)
    if not (access_role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/offboarding", "Only HR or Admin can verify and generate certificates.", "error", session=session, refreshed=refreshed)

    record = repo.get_offboarding_bundle(request_id)
    if not record:
        return _redirect_with_flash("/offboarding", "Offboarding request not found.", "error", session=session, refreshed=refreshed)

    snap = dict(record.get("intern_snapshot") or {})
    snap["last_working_day"] = record.get("last_working_day") or date.today().isoformat()
    portal_state = create_or_get_offboarding_portal(
        candidate_id=str(record.get("candidate_id") or ""),
        request_id=request_id,
        profile=snap,
    )
    progress = get_offboarding_portal_progress(portal_state)
    if not (progress["submitted"] or progress["all_signed"]):
        return _redirect_with_flash(
            f"/offboarding/{request_id}",
            "Candidate has not signed and submitted the offboarding document yet.",
            "error",
            session=session,
            refreshed=refreshed,
        )
    if not progress["handover_confirmed"]:
        return _redirect_with_flash(
            f"/offboarding/{request_id}",
            "Confirm handover given before verifying documents.",
            "error",
            session=session,
            refreshed=refreshed,
        )
    if not progress["hr_verified"]:
        return _redirect_with_flash(
            f"/offboarding/{request_id}",
            "Verify the signed documents before generating the certificate.",
            "error",
            session=session,
            refreshed=refreshed,
        )

    token = str(portal_state.get("portal_token") or "")
    existing_cert = portal_state.get("certificate_info") or {}
    candidate_name = " ".join((full_name or "").split()).strip() or str(existing_cert.get("intern_name") or portal_state.get("full_name") or snap.get("full_name") or "Intern").strip()
    role_name = " ".join((role or "").split()).strip() or str(existing_cert.get("position") or snap.get("position") or "Intern").strip()
    start_val = (start_date or "").strip() or str(existing_cert.get("start_date") or snap.get("joining_date") or "").strip()
    end_val = (end_date or "").strip() or str(existing_cert.get("completion_date") or record.get("last_working_day") or date.today().isoformat()).strip()

    try:
        if start_val:
            start_val = _valid_iso_date(start_val, "Starting date", required=True)
        if end_val:
            end_val = _valid_iso_date(end_val, "End date", required=True)
        if start_val and end_val and end_val < start_val:
            raise CMSValidationError("End date cannot be earlier than starting date.")
    except CMSValidationError as exc:
        return _redirect_with_flash(f"/offboarding/{request_id}", str(exc), "error", session=session, refreshed=refreshed)

    issue_date_iso = date.today().isoformat()
    existing_ref = str(existing_cert.get("reference_id") or "").strip()
    if re.fullmatch(r"F13-\d{4}-\d{8}", existing_ref, flags=re.IGNORECASE):
        reference_id = existing_ref.upper()
    else:
        reference_id = _allocate_unique_certificate_id(repo)
    verification_url = f"{str(request.base_url).rstrip('/')}/verify/{reference_id}"

    cert_data = {
        "intern_name": candidate_name,
        "position": role_name,
        "department": str(snap.get("department") or "").strip(),
        "start_date": start_val,
        "completion_date": end_val,
        "duration": "",
        "reference_id": reference_id,
        "verification_url": verification_url,
        "issue_date": issue_date_iso,
        "signatory_name": "Kartik Kharbanda",
        "signatory_title": "Co-founder & Director",
    }
    pdf_bytes = build_completion_certificate(cert_data)
    save_offboarding_certificate_pdf(token, pdf_bytes)
    _save_cert_metadata_to_storage(repo, reference_id, cert_data)

    portal_state["full_name"] = candidate_name
    portal_state["hr_verified"] = True
    portal_state["hr_verified_by"] = session.email
    portal_state["hr_verified_at"] = datetime.now(timezone.utc).isoformat()
    portal_state["certificate_info"] = cert_data
    save_offboarding_portal_state(token, portal_state)

    try:
        updated_snap = dict(snap)
        updated_snap["full_name"] = candidate_name
        updated_snap["position"] = role_name
        if start_val:
            updated_snap["joining_date"] = start_val
        repo.update_offboarding_request(
            request_id,
            {"intern_snapshot": updated_snap, "last_working_day": end_val, "status": "completed"},
        )
    except Exception:
        pass

    try:
        repo.add_offboarding_audit(request_id, session.email, "hr_verified_certificate_generated", {"reference_id": reference_id})
    except Exception:
        pass

    return _redirect_with_flash(
        f"/offboarding/{request_id}",
        f"Signed document verified! Certificate {reference_id} generated for {candidate_name} ({role_name}).",
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.get("/offboarding/{request_id}/portal-certificate/{mode}")
def offboarding_portal_certificate_file(request: Request, request_id: str, mode: str) -> Response:
    session, repo, _ = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        raise HTTPException(status_code=403, detail="Forbidden")
    portal_state = find_offboarding_portal(request_id=request_id)
    if not portal_state:
        record = repo.get_offboarding_bundle(request_id)
        if record:
            portal_state = find_offboarding_portal(candidate_id=str(record.get("candidate_id") or ""))
    if not portal_state or not portal_state.get("portal_token"):
        raise HTTPException(status_code=404, detail="Certificate not found.")
    pdf_bytes = load_offboarding_certificate_pdf(str(portal_state["portal_token"]))
    if not pdf_bytes:
        raise HTTPException(status_code=404, detail="Certificate PDF has not been generated yet.")
    cert_info = portal_state.get("certificate_info") or {}
    ref = str(cert_info.get("reference_id") or "certificate")
    disposition = "inline" if mode == "preview" else "attachment"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'{disposition}; filename="F13-Certificate-{ref}.pdf"',
            "Cache-Control": "no-store, max-age=0",
        },
    )


def _cert_token_serializer() -> URLSafeSerializer:
    return URLSafeSerializer(settings.session_secret, salt="f13-cert-v1")


def _encode_cert_token(cert_info: dict[str, Any]) -> str:
    payload = {
        "intern_name": str(cert_info.get("intern_name") or ""),
        "position": str(cert_info.get("position") or ""),
        "start_date": str(cert_info.get("start_date") or ""),
        "completion_date": str(cert_info.get("completion_date") or ""),
        "reference_id": str(cert_info.get("reference_id") or ""),
        "issue_date": str(cert_info.get("issue_date") or ""),
    }
    return _cert_token_serializer().dumps(payload)


def _decode_cert_token(token_str: str, expected_ref: str) -> dict[str, Any] | None:
    raw = (token_str or "").strip()
    if not raw:
        return None
    try:
        data = _cert_token_serializer().loads(raw)
    except BadSignature:
        return None
    if not isinstance(data, dict):
        return None
    ref = str(data.get("reference_id") or "").strip().upper()
    if expected_ref and ref != expected_ref:
        return None
    return data


def _save_cert_metadata_to_storage(repo: Any, ref: str, cert_info: dict[str, Any]) -> None:
    """Persist certificate metadata JSON in Supabase Storage so public links survive ephemeral /tmp resets."""
    clean_ref = (ref or "").strip().upper()
    if not clean_ref or not repo:
        return
    try:
        storage_path = f"offboarding-certificates/{clean_ref}.json"
        body = json.dumps(cert_info).encode("utf-8")
        repo.client.storage.from_(settings.storage_bucket).upload(
            storage_path,
            body,
            {"content-type": "application/json", "upsert": "true"},
        )
    except Exception:
        pass


def _load_cert_metadata_from_storage(ref: str) -> dict[str, Any] | None:
    clean_ref = (ref or "").strip().upper()
    if not clean_ref or not settings.is_configured:
        return None
    try:
        from supabase import create_client
        client = create_client(settings.supabase_url, settings.supabase_key)
        raw = client.storage.from_(settings.storage_bucket).download(f"offboarding-certificates/{clean_ref}.json")
        if raw:
            data = json.loads(raw.decode("utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return None


def _resolve_certificate_for_public(certificate_id: str, c: str = "") -> tuple[dict[str, Any] | None, bytes | None]:
    target = certificate_id.strip().upper()
    for item in list_all_offboarding_portals():
        info = item.get("certificate_info") or {}
        if str(info.get("reference_id") or "").strip().upper() == target:
            tok = str(item.get("portal_token") or "")
            pdf_bytes = load_offboarding_certificate_pdf(tok) if tok else None
            if not pdf_bytes or (b"ReportLab" in pdf_bytes and b"F13-CERT-V2" not in pdf_bytes):
                regenerated = build_completion_certificate(info)
                if regenerated:
                    pdf_bytes = regenerated
                    if tok:
                        save_offboarding_certificate_pdf(tok, pdf_bytes)
            return info, pdf_bytes

    cert_info = _decode_cert_token(c, target) or _load_cert_metadata_from_storage(target)
    if not cert_info:
        return None, None
    pdf_bytes = build_completion_certificate(cert_info)
    return cert_info, pdf_bytes


@app.get("/verify", response_class=HTMLResponse)
def verify_certificate_portal(request: Request, id: str = "") -> Response:
    """Public Certificate Verification Portal (Step 1: enter ID, Step 2: show result)."""
    clean_id = (id or "").strip().upper()
    if not clean_id:
        return templates.TemplateResponse(
            request=request,
            name="verify_certificate.html",
            context={
                "step": 1,
                "searched_id": "",
                "cert_info": None,
                "download_url": "",
            },
        )
    cert_info, _ = _resolve_certificate_for_public(clean_id)
    download_url = ""
    if cert_info:
        ref = str(cert_info.get("reference_id") or clean_id)
        tok = _encode_cert_token(cert_info)
        download_url = f"/verify/{quote(ref)}/download?c={quote(tok)}"
    return templates.TemplateResponse(
        request=request,
        name="verify_certificate.html",
        context={
            "step": 2,
            "searched_id": clean_id,
            "cert_info": cert_info,
            "download_url": download_url,
        },
        status_code=200 if cert_info else 404,
    )


@app.get("/verify/{certificate_id}", response_class=HTMLResponse)
def verify_certificate_page(request: Request, certificate_id: str, c: str = "") -> HTMLResponse:
    """Open the Certificate Verification Portal at Step 1 (enter Certificate ID)."""
    return templates.TemplateResponse(
        request=request,
        name="verify_certificate.html",
        context={
            "step": 1,
            "searched_id": "",
            "cert_info": None,
            "download_url": "",
        },
    )


@app.get("/verify/{certificate_id}/download")
def verify_certificate_download(certificate_id: str, c: str = "") -> Response:
    """Public download endpoint for an issued F13 completion certificate PDF."""
    target = certificate_id.strip().upper()
    info, pdf_bytes = _resolve_certificate_for_public(target, c)
    if info and pdf_bytes:
        ref = str(info.get("reference_id") or target)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="F13-Certificate-{ref}.pdf"',
                "Cache-Control": "no-store, max-age=0",
            },
        )
    raise HTTPException(status_code=404, detail="Certificate PDF not found.")


@app.post("/offboarding/{request_id}/send-portal-certificate")
async def offboarding_send_portal_certificate(request: Request, request_id: str) -> RedirectResponse:
    """Email the generated Certificate of Completion PDF to the intern."""
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")
    role, perms, _ = _get_access(session, repo)
    if not (role in {"admin", "hr"} or perms.get("can_manage_staff")):
        return _redirect_with_flash("/offboarding", "Only HR or Admin can send certificates.", "error", session=session, refreshed=refreshed)

    record = repo.get_offboarding_bundle(request_id)
    portal_state = find_offboarding_portal(request_id=request_id)
    if not portal_state and record:
        portal_state = find_offboarding_portal(candidate_id=str(record.get("candidate_id") or ""))
    if not portal_state or not portal_state.get("portal_token"):
        return _redirect_with_flash(f"/offboarding/{request_id}", "Generate the certificate first.", "error", session=session, refreshed=refreshed)

    token = str(portal_state["portal_token"])
    cert_info = portal_state.get("certificate_info") or {}
    pdf_bytes = load_offboarding_certificate_pdf(token)
    if (not pdf_bytes or (b"ReportLab" in pdf_bytes and b"F13-CERT-V2" not in pdf_bytes)) and cert_info:
        regenerated = build_completion_certificate(cert_info)
        if regenerated:
            pdf_bytes = regenerated
            save_offboarding_certificate_pdf(token, pdf_bytes)
    if not pdf_bytes:
        return _redirect_with_flash(f"/offboarding/{request_id}", "Certificate PDF not found. Generate it first.", "error", session=session, refreshed=refreshed)

    snap = (record or {}).get("intern_snapshot") or {}
    to_email = str(portal_state.get("email") or snap.get("email") or "").strip()
    intern_name = str(cert_info.get("intern_name") or portal_state.get("full_name") or snap.get("full_name") or "Intern").strip()
    role_name = str(cert_info.get("position") or snap.get("position") or "Intern").strip()
    ref = str(cert_info.get("reference_id") or "certificate")
    first_name = intern_name.split()[0] if intern_name else "there"

    if not settings.has_smtp or not to_email:
        return _redirect_with_flash(f"/offboarding/{request_id}", "SMTP not configured or intern email missing.", "error", session=session, refreshed=refreshed)

    sender = settings.smtp_from or settings.smtp_user or getattr(settings, "gmail_sender_email", "vivekranaoiu@gmail.com")
    msg = EmailMessage()
    msg["Subject"] = f"Certificate of Completion | F13 Technologies ({ref})"
    msg["From"] = sender
    msg["To"] = to_email
    start_raw = str(cert_info.get("start_date") or snap.get("joining_date") or "").strip()
    end_raw = str(cert_info.get("completion_date") or (record or {}).get("last_working_day") or "").strip()
    period_str = f"{start_raw} to {end_raw}" if start_raw and end_raw else (end_raw or start_raw or "Completed")
    issue_str = str(cert_info.get("issue_date") or date.today().isoformat()).strip()
    cert_payload = {
        "intern_name": intern_name,
        "position": role_name,
        "start_date": start_raw,
        "completion_date": end_raw,
        "reference_id": ref,
        "issue_date": issue_str,
    }
    _save_cert_metadata_to_storage(repo, ref, cert_payload)
    cert_token = _encode_cert_token(cert_payload)
    verify_url = str(cert_info.get("verification_url") or f"{str(request.base_url).rstrip('/')}/verify/{ref}").strip()
    download_url = f"{str(request.base_url).rstrip('/')}/verify/{ref}/download?c={quote(cert_token)}"

    msg.set_content(
        f"Dear {first_name},\n\n"
        f"Congratulations on completing your tenure as {role_name} at F13 Technologies!\n\n"
        f"Your official Certificate of Completion (Cert No: {ref}) is ready.\n\n"
        f"Download certificate: {download_url}\n\n"
        "We thank you for your contributions and wish you all the best in your future endeavours.\n\n"
        "Warm regards,\n"
        "People & Culture Team\n"
        "F13 Technologies"
    )
    preview_png = render_certificate_preview_png(
        {
            "intern_name": intern_name,
            "position": role_name,
            "start_date": start_raw,
            "completion_date": end_raw,
            "reference_id": ref,
            "issue_date": issue_str,
            "verification_url": verify_url,
        }
    )
    html_body = templates.get_template("email_certificate_completion.html").render(
        first_name=first_name,
        full_name=intern_name,
        role=role_name,
        certificate_id=ref,
        period=period_str,
        issue_date=issue_str,
        verification_url=verify_url,
        download_url=download_url,
        has_preview_png=bool(preview_png),
    )
    msg.add_alternative(html_body, subtype="html")
    html_part = msg.get_payload()[1]
    logo_path = STATIC_DIR / "img" / "f13-logo.png"
    if logo_path.exists():
        html_part.add_related(
            logo_path.read_bytes(),
            maintype="image",
            subtype="png",
            cid="f13-brand-logo",
        )
    if preview_png:
        html_part.add_related(
            preview_png,
            maintype="image",
            subtype="png",
            cid="f13-certificate-preview",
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
    except Exception as exc:
        return _redirect_with_flash(f"/offboarding/{request_id}", f"Failed to send certificate email: {exc}", "error", session=session, refreshed=refreshed)

    portal_state["certificate_sent"] = True
    portal_state["certificate_sent_at"] = datetime.now(timezone.utc).isoformat()
    save_offboarding_portal_state(token, portal_state)
    try:
        repo.update_offboarding_request(request_id, {"status": "completed"})
    except Exception:
        pass
    return _redirect_with_flash(
        f"/offboarding/{request_id}",
        f"Certificate {ref} emailed from {sender} to {to_email}!",
        "success",
        session=session,
        refreshed=refreshed,
    )


# ----------------------------------------------------------------------------
# Public Self-Service Intern Offboarding Signing Portal (No Login Required)
# ----------------------------------------------------------------------------
@app.get("/offboarding/portal/{token}", response_class=HTMLResponse)
def offboarding_portal_page(request: Request, token: str) -> Response:
    state = load_offboarding_portal_state(token)
    if not state:
        raise HTTPException(status_code=404, detail="Offboarding signing link is invalid or expired.")
    dj = state.get("documents_json") if isinstance(state.get("documents_json"), dict) else {}
    return templates.TemplateResponse(
        request=request,
        name="offboarding_portal.html",
        context={
            "token": token,
            "state": state,
            "doc_items": dj.get("items") or {},
            "signatures": dj.get("signatures") or {},
            "details": dj.get("details") or {},
            "checklist_items": EXIT_CHECKLIST_ITEMS,
            "checklist_confirmed": dj.get("checklist_confirmed") if isinstance(dj.get("checklist_confirmed"), list) else [],
            "progress": get_offboarding_portal_progress(state),
            "gmail_sender_email": settings.gmail_sender_email,
            "flash_msg": (request.query_params.get("msg") or "").strip(),
            "flash_cat": (request.query_params.get("cat") or "success").strip(),
        },
    )


@app.get("/offboarding/portal/{token}/doc/{doc_key}", response_class=HTMLResponse)
def offboarding_portal_doc_view(request: Request, token: str, doc_key: str) -> Response:
    state = load_offboarding_portal_state(token)
    if not state:
        raise HTTPException(status_code=404, detail="Offboarding signing link is invalid or expired.")
    dj = state.get("documents_json") if isinstance(state.get("documents_json"), dict) else {}
    items = dj.get("items") if isinstance(dj.get("items"), dict) else {}
    doc = items.get(doc_key)
    if not doc:
        raise HTTPException(status_code=404, detail="Offboarding document not found.")
    signatures = dj.get("signatures") if isinstance(dj.get("signatures"), dict) else {}
    sig = signatures.get(doc_key) if isinstance(signatures.get(doc_key), dict) else None
    doc_title = str(doc.get("title") or doc_key)
    short_title = str(doc.get("short_title") or doc_title)
    parsed_blocks = _parse_doc_blocks_for_print(str(doc.get("body") or ""), doc_title)
    return templates.TemplateResponse(
        request=request,
        name="onboarding_doc_print.html",
        context={
            "doc_title": doc_title,
            "short_title": short_title,
            "banner_title": doc_title.upper(),
            "intern_name": str(state.get("full_name") or ""),
            "intern_email": str(state.get("email") or ""),
            "is_edited": False,
            "is_letterhead": doc_key in {"exit_checklist", "offboarding_kit"},
            "parsed_blocks": parsed_blocks,
            "signature": sig,
        },
    )


@app.post("/offboarding/portal/{token}/sign/{doc_key}")
async def offboarding_portal_sign_doc(
    request: Request,
    token: str,
    doc_key: str,
    signed_name: str = Form(""),
    signature_data: str = Form(""),
    device_id: str = Form(""),
    draft_full_name: str = Form(""),
    draft_phone: str = Form(""),
    draft_dob: str = Form(""),
    draft_address: str = Form(""),
    draft_checklist: str = Form(""),
    draft_present: str = Form(""),
) -> RedirectResponse:
    state = load_offboarding_portal_state(token)
    if not state:
        raise HTTPException(status_code=404, detail="Offboarding signing link is invalid or expired.")
    dj = state.get("documents_json") if isinstance(state.get("documents_json"), dict) else {}
    if dj.get("submitted"):
        return RedirectResponse(url=f"/offboarding/portal/{token}?msg=Already+submitted+to+HR&cat=error", status_code=303)
    items = dj.get("items") if isinstance(dj.get("items"), dict) else {}
    if doc_key not in items:
        raise HTTPException(status_code=404, detail="Document not found.")
    clean_name = (signed_name or "").strip()
    if not clean_name:
        return RedirectResponse(url=f"/offboarding/portal/{token}?msg=Please+enter+your+full+legal+name+to+sign&cat=error", status_code=303)
    sig_data = (signature_data or "").strip()
    if sig_data and not sig_data.startswith("data:image/png;base64,"):
        sig_data = ""

    # Preserve Step 1 declaration details & exit checklist across document signing reloads
    if draft_present == "1":
        existing_details = dj.get("details") if isinstance(dj.get("details"), dict) else {}
        cand_name = (draft_full_name or "").strip() or str(existing_details.get("full_name") or state.get("full_name") or "")
        if cand_name:
            state["full_name"] = cand_name
        confirmed_indices: list[int] = []
        for raw_idx in (draft_checklist or "").split(","):
            raw_idx = raw_idx.strip()
            if raw_idx.isdigit():
                idx = int(raw_idx)
                if 0 <= idx < len(EXIT_CHECKLIST_ITEMS) and idx not in confirmed_indices:
                    confirmed_indices.append(idx)
        dj["checklist_confirmed"] = confirmed_indices
        refresh_offboarding_docs_with_details(
            dj,
            {
                "full_name": cand_name,
                "parent_name": str(existing_details.get("parent_name") or ""),
                "phone": (draft_phone or "").strip(),
                "dob": (draft_dob or "").strip(),
                "address": (draft_address or "").strip(),
                "signed_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            },
        )

    signatures = dict(dj.get("signatures") or {})
    signer_ip, ip_coords = await _capture_signer_audit_network(request)
    signatures[doc_key] = {
        "signed_name": clean_name[:120],
        "signature_data": sig_data[:250000] if sig_data else "",
        "device_id": (device_id or "").strip()[:64],
        "signer_ip": signer_ip,
        "ip_coordinates": ip_coords,
        "signed_at": datetime.now(timezone.utc).isoformat(),
    }
    dj["signatures"] = signatures
    state["documents_json"] = dj
    save_offboarding_portal_state(token, state)
    return RedirectResponse(url=f"/offboarding/portal/{token}?msg=Document+signed+successfully&cat=success", status_code=303)


def _send_offboarding_submitted_email(to_email: str, full_name: str) -> tuple[bool, str]:
    """Send the styled HTML offboarding submission confirmation email to the candidate."""
    recipient = (to_email or "").strip()
    if not recipient or not settings.has_smtp:
        return False, "SMTP_PASS / GMAIL_APP_PASSWORD not set in .env"

    sender = settings.smtp_from or settings.smtp_user or settings.gmail_sender_email
    msg = EmailMessage()
    msg["Subject"] = "Offboarding Submission | F13 Technologies"
    msg["From"] = sender
    msg["To"] = recipient
    msg.set_content(
        "\n".join([
            f"Hi {(full_name or '').strip() or 'there'},",
            "",
            "Offboarding submitted",
            "Wishing you success in your journey to greater heights.",
            "",
            "Thank you for submitting your offboarding details. We have received your information successfully.",
            "Thank you for being part of F13 Technologies. We appreciate your time and contributions.",
            "",
            "What happens next?",
            "Our People & Culture team will review your submission and contact you regarding any remaining handover, "
            "applicable asset returns and clearance formalities. Submission does not confirm that all exit "
            "formalities or final settlement are complete.",
            "",
            "F13 Technologies • People & Culture",
        ])
    )
    html_body = templates.get_template("email_offboarding_submitted.html").render(
        full_name=(full_name or "").strip(),
    )
    msg.add_alternative(html_body, subtype="html")
    html_part = msg.get_payload()[1]
    logo_path = STATIC_DIR / "img" / "f13-logo.png"
    farewell_path = STATIC_DIR / "img" / "f13-offboarding-farewell.png"
    if logo_path.exists():
        html_part.add_related(
            logo_path.read_bytes(),
            maintype="image",
            subtype="png",
            cid="f13-brand-logo",
        )
    if farewell_path.exists():
        html_part.add_related(
            farewell_path.read_bytes(),
            maintype="image",
            subtype="png",
            cid="f13-offboarding-farewell",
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


@app.post("/offboarding/portal/{token}/submit")
async def offboarding_portal_submit(request: Request, token: str) -> RedirectResponse:
    state = load_offboarding_portal_state(token)
    if not state:
        raise HTTPException(status_code=404, detail="Offboarding signing link is invalid or expired.")
    dj = state.get("documents_json") if isinstance(state.get("documents_json"), dict) else {}
    if dj.get("submitted"):
        return RedirectResponse(url=f"/offboarding/portal/{token}", status_code=303)
    form = await request.form()
    candidate_name = str(form.get("full_name") or state.get("full_name") or "").strip()
    parent_name = str(form.get("parent_name") or "").strip()
    phone = str(form.get("phone") or "").strip()
    dob = str(form.get("dob") or "").strip()
    address = str(form.get("address") or "").strip()
    if not (candidate_name and phone and dob and address):
        return RedirectResponse(
            url=f"/offboarding/portal/{token}?msg=Please+fill+in+all+required+declaration+details&cat=error",
            status_code=303,
        )
    progress = get_offboarding_portal_progress(state)
    if not progress["all_signed"]:
        return RedirectResponse(
            url=f"/offboarding/portal/{token}?msg=Please+sign+the+offboarding+document+before+submitting&cat=error",
            status_code=303,
        )
    confirmed = [idx for idx in range(len(EXIT_CHECKLIST_ITEMS)) if form.get(f"checklist_{idx}")]
    if len(confirmed) < len(EXIT_CHECKLIST_ITEMS):
        return RedirectResponse(
            url=f"/offboarding/portal/{token}?msg=Please+confirm+all+exit+checklist+items+before+submitting&cat=error",
            status_code=303,
        )
    dj["checklist_confirmed"] = confirmed
    state["full_name"] = candidate_name
    refresh_offboarding_docs_with_details(
        dj,
        {
            "full_name": candidate_name,
            "parent_name": parent_name,
            "phone": phone,
            "dob": dob,
            "address": address,
            "signed_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        },
    )
    dj["submitted"] = True
    dj["submitted_at"] = datetime.now(timezone.utc).isoformat()
    state["documents_json"] = dj
    save_offboarding_portal_state(token, state)

    _notify_offboarding_email(
        settings.gmail_sender_email,
        f"Offboarding Documents Signed — {state.get('full_name', 'Intern')}",
        f"{state.get('full_name', 'An intern')} ({state.get('email', '')}) has signed and submitted all 4 offboarding documents.\n"
        f"Contact: {phone}\nAddress: {address}\nDOB: {dob}",
    )
    return RedirectResponse(url=f"/offboarding/portal/{token}", status_code=303)


@app.post("/users")
async def create_user_submit(
    request: Request,
    email: str = Form(""),
    full_name: str = Form(""),
    role: str = Form("editor"),
    password: str = Form(""),
    redirect_to: str = Form("/users"),
    company_only: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    safe_redirect = redirect_to if redirect_to in {"/users", "/onboarding"} else "/users"

    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/", "Only Admin or HR can add staff.", "error", session=session, refreshed=refreshed
        )

    # Prevent HR from escalating a staff member to full Admin unless current user is Admin
    target_role = (role or "editor").strip().lower()
    if target_role == "admin" and cur_role != "admin":
        return _redirect_with_flash(
            safe_redirect, "Only an Admin can assign the Admin role.", "error", session=session, refreshed=refreshed
        )

    if company_only == "1":
        email_norm = (email or "").strip().lower()
        allowed_members: dict[str, str] = {}
        try:
            db_cands = repo.list_onboarding_candidates()
        except CMSDatabaseError:
            db_cands = []
        for cand in _merge_company_candidates(db_cands):
            if (cand.get("status") or "").strip().lower() == "active":
                em = (cand.get("email") or "").strip().lower()
                if em:
                    allowed_members[em] = (cand.get("full_name") or "").strip()
        try:
            for u in repo.list_users():
                em = (u.get("email") or "").strip().lower()
                if em and em not in allowed_members:
                    allowed_members[em] = (u.get("full_name") or "").strip()
        except (CMSDatabaseError, CMSSchemaUpgradeNeeded):
            pass
        if not email_norm or email_norm not in allowed_members:
            return _redirect_with_flash(
                safe_redirect,
                f'Verification failed: "{email}" is not an active company member.',
                "error",
                session=session,
                refreshed=refreshed,
            )
        if not (full_name or "").strip():
            full_name = allowed_members[email_norm]

    submitted_perms = await _parse_form_permissions(request)

    try:
        saved, auth_created = repo.create_cms_user(
            email=email,
            full_name=full_name,
            role=target_role,
            password=password,
            permissions=submitted_perms,
            added_by=session.email,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            safe_redirect, str(exc), "error", session=session, refreshed=refreshed
        )

    role_label = {"admin": "Admin", "hr": "HR", "editor": "Staff / Editor"}.get(target_role, target_role.title())
    if auth_created:
        msg = f'{role_label} "{saved.get("email", email)}" created with login credentials & permissions!'
    elif password and not settings.has_service_role:
        msg = (
            f'Permissions saved for "{saved.get("email", email)}" ({role_label}). '
            "To auto-create Supabase Auth logins directly, add SUPABASE_SERVICE_ROLE_KEY in .env / Vercel."
        )
    else:
        msg = f'Permissions saved for "{saved.get("email", email)}" ({role_label}).'
    return _redirect_with_flash(
        safe_redirect, msg, "success", session=session, refreshed=refreshed
    )


@app.post("/users/{role_id}/role")
async def update_user_role_submit(
    request: Request,
    role_id: str,
    role: str = Form("editor"),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/", "Only Admin or HR can update staff permissions.", "error", session=session, refreshed=refreshed
        )

    target_role = (role or "editor").strip().lower()
    if target_role == "admin" and cur_role != "admin":
        return _redirect_with_flash(
            "/users", "Only an Admin can assign the Admin role.", "error", session=session, refreshed=refreshed
        )

    submitted_perms = await _parse_form_permissions(request)

    try:
        updated = repo.update_user_role(role_id, target_role, permissions=submitted_perms)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            "/users", str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        "/users",
        f'Updated role & permissions for "{updated.get("email", "user")}".',
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.post("/users/{role_id}/delete")
async def delete_user_submit(request: Request, role_id: str) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    cur_role, cur_perms, _ = _get_access(session, repo)
    if not (cur_role in {"admin", "hr"} or cur_perms.get("can_manage_staff")):
        return _redirect_with_flash(
            "/", "Only Admin or HR can remove staff.", "error", session=session, refreshed=refreshed
        )

    try:
        repo.delete_cms_user(role_id)
    except CMSDatabaseError as exc:
        return _redirect_with_flash(
            "/users", str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        "/users", "Staff account access removed.", "success", session=session, refreshed=refreshed
    )


# ----------------------------------------------------------------------------
# Authenticated JSON API for Pickers & Inline Uploads
# ----------------------------------------------------------------------------
@app.get("/api/media")
async def api_list_media(
    request: Request,
    type: str = "",
    category: str = "",
) -> JSONResponse:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return JSONResponse({"error": "Authentication required."}, status_code=401)
    try:
        items = repo.list_media(media_type=type, category=category)
    except CMSDatabaseError as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)
    response = JSONResponse({"items": items})
    if refreshed:
        _set_session_cookie(response, session)
    return response


@app.post("/api/media/upload")
async def api_upload_media(
    request: Request,
    file: UploadFile = File(...),
    category: str = Form(""),
) -> JSONResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return JSONResponse({"error": "Authentication required."}, status_code=401)
    try:
        content = await file.read(settings.max_upload_bytes + 1)
        item = repo.upload_media(
            filename=file.filename or "upload.png",
            content=content,
            content_type=file.content_type,
            category=category,
        )
    except CMSValidationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except CMSDatabaseError as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)

    response = JSONResponse({"item": item}, status_code=201)
    if refreshed:
        _set_session_cookie(response, session)
    return response


# ----------------------------------------------------------------------------
# Public Read-Only Headless CMS JSON API (for your dynamic frontend website)
# ----------------------------------------------------------------------------
@app.get("/api/public/overview")
async def api_public_overview() -> JSONResponse:
    if not settings.is_configured:
        return _public_cors_json({"error": "Supabase is not configured."}, status_code=503)
    try:
        repo = _public_repo()
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_cats = pool.submit(repo.list_categories, False)
            f_pages = pool.submit(repo.list_pages, status="published", include_block_counts=True)
            categories = f_cats.result()
            pages = f_pages.result()
    except CMSDatabaseError as exc:
        return _public_cors_json({"error": str(exc)}, status_code=500)
    return _public_cors_json({"categories": categories, "pages": pages})


@app.get("/api/public/sections/{category_slug}")
async def api_public_section(category_slug: str) -> JSONResponse:
    if not settings.is_configured:
        return _public_cors_json({"error": "Supabase is not configured."}, status_code=503)
    try:
        repo = _public_repo()
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_cat = pool.submit(repo.get_category_by_slug, category_slug)
            f_blocks = pool.submit(repo.list_blocks, category=category_slug, status="published")
            f_media = pool.submit(repo.list_media, category=category_slug)
            category = f_cat.result()
            if not category:
                return _public_cors_json({"error": "Section category not found."}, status_code=404)
            blocks = f_blocks.result()
            media = f_media.result()
    except CMSDatabaseError as exc:
        return _public_cors_json({"error": str(exc)}, status_code=500)
    return _public_cors_json(
        {
            "category": category,
            "blocks": blocks,
            "media": media,
        }
    )


@app.get("/api/public/pages")
async def api_public_pages(category: str = "") -> JSONResponse:
    if not settings.is_configured:
        return _public_cors_json({"error": "Supabase is not configured."}, status_code=503)
    try:
        repo = _public_repo()
        pages = repo.list_pages(status="published", category=category, include_block_counts=True)
    except CMSDatabaseError as exc:
        return _public_cors_json({"error": str(exc)}, status_code=500)
    return _public_cors_json({"pages": pages})


@app.get("/api/public/pages/{slug}")
async def api_public_page_detail(slug: str) -> JSONResponse:
    if not settings.is_configured:
        return _public_cors_json({"error": "Supabase is not configured."}, status_code=503)
    try:
        repo = _public_repo()
        page = repo.get_page_by_slug(slug)
        if not page or page.get("status") != "published":
            return _public_cors_json({"error": "Published page not found."}, status_code=404)
        blocks = repo.list_blocks(page_id=page["id"], status="published")
    except CMSDatabaseError as exc:
        return _public_cors_json({"error": str(exc)}, status_code=500)
    return _public_cors_json({"page": page, "blocks": blocks})


@app.get("/api/public/media")
async def api_public_media(type: str = "", category: str = "") -> JSONResponse:
    if not settings.is_configured:
        return _public_cors_json({"error": "Supabase is not configured."}, status_code=503)
    try:
        repo = _public_repo()
        items = repo.list_media(media_type=type, category=category)
    except CMSDatabaseError as exc:
        return _public_cors_json({"error": str(exc)}, status_code=500)
    return _public_cors_json({"items": items})
