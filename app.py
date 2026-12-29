"""PulseCMS — Dynamic Modular CMS Dashboard (FastAPI + Jinja2 + Supabase)."""

from __future__ import annotations

import html
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlparse

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from config import settings
from db import (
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
FLASH_COOKIE_NAME = "pulsecms_flash"

serializer = URLSafeTimedSerializer(settings.session_secret, salt="pulsecms-session-v1")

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

    base_context = {
        "request": request,
        "app_name": settings.app_name,
        "is_configured": settings.is_configured,
        "storage_bucket": settings.storage_bucket,
        "current_user": {"id": session.user_id, "email": session.email} if session else None,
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

    try:
        created = repo.create_page(
            title=title,
            slug=slug,
            description=description,
            category=category,
            status=status,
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

    try:
        updated = repo.update_page(
            page_id,
            title=title,
            slug=slug,
            description=description,
            category=category,
            status=status,
            seo_title=seo_title,
            seo_description=seo_description,
            sort_order=sort_order,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            f"/pages/{page_id}", str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        f"/pages/{page_id}",
        f'Page "{updated.get("title", title)}" settings updated.',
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
            status=status,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            redirect_to, str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        redirect_to,
        f"{block_type.replace('_', ' ').title()} block added.",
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
            status=status,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            redirect_to, str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        redirect_to, "Block updated.", "success", session=session, refreshed=refreshed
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

    form_post = {
        "id": None,
        "title": title,
        "slug": slug,
        "content": content,
        "author": author or _default_author(session),
        "status": status,
        "category": category,
        "featured_image_url": featured_image_url,
    }

    try:
        created = repo.create_post(
            title=title,
            slug=slug,
            content=content,
            author=author or _default_author(session),
            status=status,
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

    label = "published" if created.get("status") == "published" else "saved as draft"
    return _redirect_with_flash(
        "/posts",
        f'Post "{created.get("title", title)}" {label}.',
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

    form_post = {
        "id": post_id,
        "title": title,
        "slug": slug,
        "content": content,
        "author": author,
        "status": status,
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
            status=status,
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

    return _redirect_with_flash(
        f"/posts/{post_id}/edit",
        f'Post "{updated.get("title", title)}" updated.',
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
