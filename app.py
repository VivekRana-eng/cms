"""F13CMS — Dynamic Modular CMS Dashboard (FastAPI + Jinja2 + Supabase)."""

from __future__ import annotations

import html
import json
import mimetypes
import smtplib
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.message import EmailMessage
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
from onboarding_docs import (
    JOINING_POSTER_URL,
    ONBOARDING_DOC_TEMPLATES,
    build_sending_documents,
    get_master_templates_for_ui,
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
    invalidate_role_cache,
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
async def add_cache_and_security_headers(request: Request, call_next: Any) -> Response:
    response = await call_next(request)
    # Baseline security headers (SAMEORIGIN preserves our internal certificate preview iframe)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")

    path = request.url.path
    if path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "public, max-age=86400")
    elif path.startswith("/api/public/"):
        if response.status_code == 200:
            response.headers.setdefault(
                "Cache-Control", "public, max-age=30, stale-while-revalidate=60"
            )
        else:
            response.headers.setdefault("Cache-Control", "no-store")
    elif not path.startswith("/validate/") and path != "/health":
        # Prevent browser back-button from displaying cached authenticated pages after Sign Out
        ct = response.headers.get("content-type", "")
        if "text/html" in ct or path == "/logout":
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
            response.headers["Pragma"] = "no-cache"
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

    invalidate_role_cache(session.email)
    response = RedirectResponse(url="/", status_code=303)
    _set_session_cookie(response, session)
    _set_flash(response, f"Welcome back, {session.email}.", "success")
    return response


@app.post("/logout")
async def logout(request: Request) -> RedirectResponse:
    _require_same_origin(request)
    session = _read_session(request)
    if session:
        invalidate_role_cache(session.email)
        sign_out_admin(session.access_token)
    response = _redirect_to_login("You have been signed out.", "info")
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response.headers["Pragma"] = "no-cache"
    return response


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
        + len(pending.get("offboarding", []))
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


def _send_onboarding_email(
    *,
    to_email: str,
    full_name: str,
    doc_notes: str = "",
    documents_json: dict[str, Any] | None = None,
    doc_name: str = "",
    doc_bytes: bytes | None = None,
    doc_url: str = "",
) -> tuple[bool, str]:
    """Send onboarding signing request email (with per-intern sending copies) via SMTP."""
    if not settings.has_smtp:
        return False, "SMTP not configured"

    sender = settings.smtp_from or settings.smtp_user
    msg = EmailMessage()
    msg["Subject"] = "F13 Technologies — Onboarding Documents for Signature"
    msg["From"] = sender
    msg["To"] = to_email

    lines = [
        f"Hi {full_name},",
        "",
        "Welcome to F13 Technologies!",
        "Please find your onboarding document(s) below for review and signature.",
    ]
    if doc_notes:
        lines.extend(["", doc_notes.strip()])
    if doc_url:
        lines.extend(["", f"Attached document link: {doc_url}"])

    docs_items = (documents_json or {}).get("items") if isinstance(documents_json, dict) else {}
    if isinstance(docs_items, dict):
        for doc in docs_items.values():
            title = doc.get("title") or "Document"
            body = (doc.get("body") or "").strip()
            if body:
                lines.extend(["", "=" * 60, title, "=" * 60, body])

    lines.extend([
        "",
        "Once signed, please reply to this email with the signed copy and required details so HR can activate your onboarding.",
        "",
        "Best regards,",
        "HR Team — F13 Technologies",
    ])
    msg.set_content("\n".join(lines))

    # Attach each sending copy as a clean .txt file for easy reading/printing
    if isinstance(docs_items, dict):
        for key, doc in docs_items.items():
            body = (doc.get("body") or "").strip()
            if body:
                msg.add_attachment(
                    body.encode("utf-8"),
                    maintype="text",
                    subtype="plain",
                    filename=f"F13_{key}_{full_name.replace(' ', '_')[:30]}.txt",
                )

    # Attach the "I am Joining" poster if included in the kit
    if isinstance(documents_json, dict) and documents_json.get("include_poster"):
        poster_path = STATIC_DIR / "img" / "f13-joining-poster.jpg"
        if poster_path.exists():
            msg.add_attachment(
                poster_path.read_bytes(),
                maintype="image",
                subtype="jpeg",
                filename="I_am_Joining_F13_Technologies.jpg",
            )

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

    rejected_candidates = [c for c in candidates if (c.get("status") or "") == "rejected"]
    pending_candidates = [c for c in candidates if (c.get("status") or "") == "pending_admin"]
    processing_candidates = [c for c in candidates if (c.get("status") or "") == "processing"]
    active_candidates = [c for c in candidates if (c.get("status") or "") == "active"]
    active_interns_demo = not active_candidates
    if active_interns_demo:
        active_candidates = [
            {
                "id": "demo-asha-mehta",
                "full_name": "Asha Mehta",
                "email": "asha.mehta@example.com",
                "status": "active",
                "activated_at": "2026-12-02",
                "intern_info": "Phone: +91 90000 00001\nIntern Type: Paid\nRole / Team: Product Design Intern · UX Team\nMentor / Manager: Riya Sharma\nJoining Date: 2026-12-02",
            },
            {
                "id": "demo-rohan-kapoor",
                "full_name": "Rohan Kapoor",
                "email": "rohan.kapoor@example.com",
                "status": "active",
                "activated_at": "2026-12-09",
                "intern_info": "Phone: +91 90000 00002\nIntern Type: Unpaid\nRole / Team: Software Engineering Intern · Platform Team\nMentor / Manager: Arjun Nair\nJoining Date: 2026-12-09",
            },
            {
                "id": "demo-sana-khan",
                "full_name": "Sana Khan",
                "email": "sana.khan@example.com",
                "status": "active",
                "activated_at": "2026-12-16",
                "intern_info": "Phone: +91 90000 00003\nIntern Type: Paid\nRole / Team: People Operations Intern · HR Team\nMentor / Manager: Neha Verma\nJoining Date: 2026-12-16",
            },
        ]

    return _render(
        request,
        "onboarding.html",
        {
            "page_title": "Onboarding",
            "active_nav": "onboarding",
            "sidebar_categories": categories,
            "rejected_candidates": rejected_candidates,
            "pending_candidates": pending_candidates,
            "processing_candidates": processing_candidates,
            "active_candidates": active_candidates,
            "active_interns_demo": active_interns_demo,
            "doc_templates": get_master_templates_for_ui(),
            "joining_poster_url": JOINING_POSTER_URL,
            "has_smtp": settings.has_smtp,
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
        if not blocks and (
            low == title_norm
            or low.startswith("fxiii enhance private limited")
            or low.startswith("fxiii enhance pvt ltd")
            or low.startswith("regd. add:")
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
    is_letterhead = doc_key in {"offer_letter", "notice", "checklist"}
    banner_map = {
        "offer_letter": "STRICTLY PRIVATE AND CONFIDENTIAL",
        "terms": "TERMS OF INTERNSHIP",
        "nda": "Intern Non-Disclosure and Confidentiality Agreement",
        "notice": "NOTICE",
        "checklist": "DOCUMENTS TO BE SUBMITTED BY YOU",
    }
    parsed_blocks = _parse_doc_blocks_for_print(str(doc.get("body") or ""), doc_title)

    return templates.TemplateResponse(
        request=request,
        name="onboarding_doc_print.html",
        context={
            "doc_title": doc_title,
            "short_title": short_title,
            "banner_title": banner_map.get(doc_key, doc_title),
            "intern_name": str(cand.get("full_name") or ""),
            "intern_email": str(cand.get("email") or ""),
            "is_edited": bool(doc.get("edited")),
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

    try:
        repo.create_onboarding_candidate(
            full_name=name_clean,
            email=email_clean,
            doc_notes=doc_notes,
            documents_json=documents_json,
            sent_doc_name=sent_doc_name,
            sent_doc_url=sent_doc_url,
            email_sent=False,
            added_by=session.email,
            status="pending_admin",
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            "/onboarding", str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        "/onboarding",
        f'Onboarding request for "{name_clean}" sent to Admin for approval!',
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


@app.post("/users")
async def create_user_submit(
    request: Request,
    email: str = Form(""),
    full_name: str = Form(""),
    role: str = Form("editor"),
    password: str = Form(""),
    redirect_to: str = Form("/users"),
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


# ----------------------------------------------------------------------------
# Complete Offboarding Portal, Certificate Generator & Public QR Validator
# ----------------------------------------------------------------------------
def _offboarding_service(repo: CMSRepository) -> Any:
    """Build OffboardingService using the same Supabase client (supports mocking)."""
    from offboarding_service import OffboardingService

    if hasattr(repo, "offboarding_service"):
        return repo.offboarding_service
    return OffboardingService(repo.client)


def _require_hr_or_admin(session: AuthSession | None, repo: CMSRepository | None) -> tuple[bool, str, dict[str, bool]]:
    if not session or not repo:
        return False, "", {}
    role, perms, _ = _get_access(session, repo)
    allowed = role in {"admin", "hr"} or bool(perms.get("can_manage_staff"))
    return allowed, role, perms


@app.get("/offboarding", response_class=HTMLResponse)
def offboarding_dashboard(
    request: Request,
    tab: str = "requests",
    q: str = "",
    status: str = "",
    department: str = "",
    lwd: str = "",
    intern: str = "",
) -> Response:
    from certificate_gen import get_certificate_asset_paths
    from offboarding_service import OFFBOARDING_REASONS, OFFBOARDING_STATUSES

    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    allowed, role, _ = _require_hr_or_admin(session, repo)
    if not allowed:
        return _redirect_with_flash("/", "Only HR or Admin can access Offboarding.", "error", session=session, refreshed=refreshed)

    svc = _offboarding_service(repo)
    categories = _load_sidebar_categories(repo)
    error: str | None = None
    all_rows: list[dict[str, Any]] = []
    filtered_rows: list[dict[str, Any]] = []
    eligible_interns: list[dict[str, Any]] = []
    former_interns: list[dict[str, Any]] = []
    notifications: list[dict[str, Any]] = []

    try:
        # Fetch all requests ONCE and filter in memory; run independent queries in parallel!
        with ThreadPoolExecutor(max_workers=4) as pool:
            f_reqs = pool.submit(svc.list_requests)
            f_elig = pool.submit(svc.list_eligible_interns)
            f_former = pool.submit(svc.list_former_interns, q if tab == "former" else "")
            f_notif = pool.submit(svc.list_notifications, role)
            all_rows = f_reqs.result()
            eligible_interns = f_elig.result()
            former_interns = f_former.result()
            notifications = f_notif.result()

        ql = (q or "").strip().lower()
        stl = (status or "").strip().lower()
        deptl = (department or "").strip().lower()
        lwds = (lwd or "").strip()
        filtered_rows = []
        for row in all_rows:
            if stl and (row.get("status") or "").lower() != stl:
                continue
            if deptl and deptl not in (row.get("department") or "").lower():
                continue
            if lwds and str(row.get("last_working_day") or "")[:10] != lwds:
                continue
            if ql:
                blob = " ".join([
                    str(row.get("full_name") or ""),
                    str(row.get("email") or ""),
                    str(row.get("position") or ""),
                    str(row.get("department") or ""),
                    str(row.get("employee_code") or ""),
                ]).lower()
                if ql not in blob:
                    continue
            filtered_rows.append(row)
    except CMSDatabaseError as exc:
        error = str(exc)

    metrics = svc.get_dashboard_metrics(all_rows)
    assets = get_certificate_asset_paths()
    unread_count = sum(1 for n in notifications if not n.get("is_read"))

    revision_requests = [r for r in filtered_rows if (r.get("status") or "") == "requires_revision"]
    pending_requests = [
        r for r in filtered_rows if (r.get("status") or "") in {"draft", "submitted", "pending_admin"}
    ]
    clearance_requests = [
        r
        for r in filtered_rows
        if (r.get("status") or "")
        in {
            "approved",
            "clearance_in_progress",
            "dept_clearance_pending",
            "hr_clearance_pending",
            "it_clearance_pending",
            "finance_clearance_pending",
            "final_verification",
        }
    ]
    certificate_requests = [
        r
        for r in filtered_rows
        if (r.get("status") or "")
        in {"certificate_generation", "certificate_review", "certificate_approved", "certificate_sent"}
    ]
    completed_requests = [r for r in filtered_rows if (r.get("status") or "") == "completed"]

    return _render(
        request,
        "offboarding.html",
        {
            "page_title": "Offboarding",
            "active_nav": "offboarding",
            "sidebar_categories": categories,
            "active_tab": tab if tab in {"requests", "former", "notifications"} else "requests",
            "metrics": metrics,
            "requests_list": filtered_rows,
            "revision_requests": revision_requests,
            "pending_requests": pending_requests,
            "clearance_requests": clearance_requests,
            "certificate_requests": certificate_requests,
            "completed_requests": completed_requests,
            "eligible_interns": eligible_interns,
            "former_interns": former_interns,
            "notifications": notifications,
            "unread_count": unread_count,
            "status_options": OFFBOARDING_STATUSES,
            "offboarding_reasons": OFFBOARDING_REASONS,
            "filter_q": q,
            "filter_status": status,
            "filter_department": department,
            "filter_lwd": lwd,
            "preselect_intern": intern,
            "has_smtp": settings.has_smtp,
            "cert_assets": {
                "has_seal": bool(assets["seal"]),
                "has_signature": bool(assets["signature"]),
            },
            "error": error,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.post("/offboarding")
async def offboarding_create_submit(
    request: Request,
    candidate_id: str = Form(""),
    last_working_day: str = Form(""),
    reason: str = Form(""),
    exit_remarks: str = Form(""),
    additional_comments: str = Form(""),
    handover_info: str = Form(""),
    pronoun: str = Form("they"),
    submit_action: str = Form("submit"),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    allowed, role, _ = _require_hr_or_admin(session, repo)
    if not allowed:
        return _redirect_with_flash("/", "Only HR or Admin can initiate offboarding.", "error", session=session, refreshed=refreshed)

    svc = _offboarding_service(repo)
    try:
        created = svc.create_request(
            candidate_id=candidate_id,
            last_working_day=last_working_day,
            reason=reason,
            exit_remarks=exit_remarks,
            additional_comments=additional_comments,
            handover_info=handover_info,
            pronoun=pronoun,
            submit_action=submit_action,
            actor_email=session.email,
            actor_role=role,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash("/offboarding", str(exc), "error", session=session, refreshed=refreshed)

    dest = f"/offboarding/{created['id']}" if created.get("id") else "/offboarding"
    msg = (
        f'Offboarding request for "{created.get("full_name", "Intern")}" submitted to Admin!'
        if submit_action == "submit"
        else f'Offboarding draft saved for "{created.get("full_name", "Intern")}".'
    )
    return _redirect_with_flash(dest, msg, "success", session=session, refreshed=refreshed)


@app.post("/offboarding/certificate-assets")
async def offboarding_upload_cert_assets(
    request: Request,
    official_seal: UploadFile | None = File(None),
    authorized_signature: UploadFile | None = File(None),
) -> RedirectResponse:
    from certificate_gen import (
        CERT_ASSETS_DIR,
        OFFICIAL_SEAL_FILENAME,
        OFFICIAL_SIGNATURE_FILENAME,
    )

    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    _, is_admin, _ = _get_role_info(session, repo)
    if not is_admin:
        return _redirect_with_flash("/offboarding", "Only Admin can upload official certificate seal or signature assets.", "error", session=session, refreshed=refreshed)

    PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
    try:
        CERT_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        return _redirect_with_flash(
            "/offboarding",
            "This serverless host has a read-only filesystem; upload official seal/signature PNGs to static/assets/certificate/ in the repository and redeploy.",
            "info",
            session=session,
            refreshed=refreshed,
        )
    saved: list[str] = []
    rejected: list[str] = []
    try:
        if official_seal and official_seal.filename:
            data = await official_seal.read(5 * 1024 * 1024)
            if data and data.startswith(PNG_MAGIC):
                (CERT_ASSETS_DIR / OFFICIAL_SEAL_FILENAME).write_bytes(data)
                saved.append("official seal")
            elif data:
                rejected.append("official seal (must be a valid PNG)")
        if authorized_signature and authorized_signature.filename:
            data = await authorized_signature.read(5 * 1024 * 1024)
            if data and data.startswith(PNG_MAGIC):
                (CERT_ASSETS_DIR / OFFICIAL_SIGNATURE_FILENAME).write_bytes(data)
                saved.append("authorized signature")
            elif data:
                rejected.append("authorized signature (must be a valid PNG)")
    except OSError:
        return _redirect_with_flash(
            "/offboarding",
            "Cannot write PNG files on read-only serverless filesystem.",
            "error",
            session=session,
            refreshed=refreshed,
        )

    if rejected and not saved:
        return _redirect_with_flash("/offboarding", f"Rejected invalid file(s): {', '.join(rejected)}.", "error", session=session, refreshed=refreshed)
    if not saved:
        return _redirect_with_flash("/offboarding", "No PNG file selected.", "info", session=session, refreshed=refreshed)
    return _redirect_with_flash(
        "/offboarding",
        f"Uploaded {', '.join(saved)}. Regenerate any certificate to embed the updated image.",
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.post("/offboarding/notifications/{notif_id}/read")
async def offboarding_mark_notif_read(request: Request, notif_id: str) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    svc = _offboarding_service(repo)
    svc.mark_notification_read(notif_id, session.email)
    return _redirect_with_flash("/offboarding?tab=notifications", "Notification marked as read.", "info", session=session, refreshed=refreshed)


@app.get("/offboarding/{offboarding_id}", response_class=HTMLResponse)
def offboarding_detail_page(request: Request, offboarding_id: str) -> Response:
    from datetime import date as _date
    from offboarding_service import DEPARTMENT_LABELS, DEPARTMENT_ORDER, OFFBOARDING_STATUSES

    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    allowed, _, _ = _require_hr_or_admin(session, repo)
    if not allowed:
        return _redirect_with_flash("/", "Only HR or Admin can view offboarding records.", "error", session=session, refreshed=refreshed)

    svc = _offboarding_service(repo)
    detail = svc.get_detail(offboarding_id)
    if not detail:
        return _redirect_with_flash("/offboarding", "Offboarding record not found.", "error", session=session, refreshed=refreshed)

    mandatory_pending = sum(
        1 for i in detail["checklists"]
        if i.get("is_mandatory") and i.get("status") not in {"completed", "na"}
    )
    categories = _load_sidebar_categories(repo)

    return _render(
        request,
        "offboarding_detail.html",
        {
            "page_title": f"Offboarding · {detail['request'].get('full_name', '')}",
            "active_nav": "offboarding",
            "sidebar_categories": categories,
            "req": detail["request"],
            "candidate": detail["candidate"],
            "checklists": detail["checklists"],
            "grouped_checklists": detail["grouped_checklists"],
            "clearances": detail["clearances"],
            "approvals": detail["approvals"],
            "exit_interview": detail["exit_interview"],
            "cert": detail["certificate"],
            "cert_versions": detail["certificate_versions"],
            "email_logs": detail["email_logs"],
            "audit_logs": detail["audit_logs"],
            "mandatory_pending_count": mandatory_pending,
            "status_timeline": OFFBOARDING_STATUSES,
            "dept_order": DEPARTMENT_ORDER,
            "dept_labels": DEPARTMENT_LABELS,
            "today_iso": _date.today().isoformat(),
            "error": None,
        },
        session=session,
        repo=repo,
        refreshed=refreshed,
    )


@app.post("/offboarding/{offboarding_id}/update")
async def offboarding_update_submit(
    request: Request,
    offboarding_id: str,
    last_working_day: str = Form(""),
    reason: str = Form(""),
    exit_remarks: str = Form(""),
    additional_comments: str = Form(""),
    handover_info: str = Form(""),
    department: str = Form(""),
    position: str = Form(""),
    reporting_manager: str = Form(""),
    pronoun: str = Form("they"),
    submit_action: str = Form("submit"),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    allowed, role, _ = _require_hr_or_admin(session, repo)
    if not allowed:
        return _redirect_with_flash("/", "Access denied.", "error", session=session, refreshed=refreshed)

    svc = _offboarding_service(repo)
    try:
        svc.update_and_resubmit(
            offboarding_id,
            last_working_day=last_working_day,
            reason=reason,
            exit_remarks=exit_remarks,
            additional_comments=additional_comments,
            handover_info=handover_info,
            department=department,
            position=position,
            reporting_manager=reporting_manager,
            pronoun=pronoun,
            submit=(submit_action == "submit"),
            actor_email=session.email,
            actor_role=role,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{offboarding_id}", str(exc), "error", session=session, refreshed=refreshed)
    msg = "Request submitted to Admin for review." if submit_action == "submit" else "Draft updated."
    return _redirect_with_flash(f"/offboarding/{offboarding_id}", msg, "success", session=session, refreshed=refreshed)


@app.post("/offboarding/{offboarding_id}/approve")
async def offboarding_approve_submit(
    request: Request,
    offboarding_id: str,
    feedback: str = Form(""),
    next_url: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    _, is_admin, _ = _get_role_info(session, repo)
    dest = _safe_next_url(next_url, f"/offboarding/{offboarding_id}")
    if not is_admin:
        return _redirect_with_flash(dest, "Only Admin can approve offboarding requests.", "error", session=session, refreshed=refreshed)

    svc = _offboarding_service(repo)
    try:
        svc.approve_request(offboarding_id, actor_email=session.email, feedback=feedback)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(dest, str(exc), "error", session=session, refreshed=refreshed)
    return _redirect_with_flash(dest, "Offboarding approved! 5-department clearance checklist initiated.", "success", session=session, refreshed=refreshed)


@app.post("/offboarding/{offboarding_id}/reject")
async def offboarding_reject_submit(
    request: Request,
    offboarding_id: str,
    feedback: str = Form(""),
    next_url: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    _, is_admin, _ = _get_role_info(session, repo)
    dest = _safe_next_url(next_url, f"/offboarding/{offboarding_id}")
    if not is_admin:
        return _redirect_with_flash(dest, "Only Admin can reject offboarding requests.", "error", session=session, refreshed=refreshed)

    svc = _offboarding_service(repo)
    try:
        svc.reject_request(offboarding_id, actor_email=session.email, feedback=feedback)
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(dest, str(exc), "error", session=session, refreshed=refreshed)
    return _redirect_with_flash(dest, "Offboarding request returned to HR with feedback.", "info", session=session, refreshed=refreshed)


@app.post("/offboarding/{offboarding_id}/checklist/{item_id}")
async def offboarding_checklist_update(
    request: Request,
    offboarding_id: str,
    item_id: str,
    status: str = Form("pending"),
    comments: str = Form(""),
    assigned_to: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    allowed, role, _ = _require_hr_or_admin(session, repo)
    if not allowed:
        return _redirect_with_flash("/", "Access denied.", "error", session=session, refreshed=refreshed)

    svc = _offboarding_service(repo)
    try:
        svc.update_checklist_item(
            offboarding_id,
            item_id,
            status=status,
            comments=comments,
            assigned_to=assigned_to,
            actor_email=session.email,
            actor_role=role,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{offboarding_id}", str(exc), "error", session=session, refreshed=refreshed)
    return _redirect_with_flash(f"/offboarding/{offboarding_id}", "Clearance task updated.", "success", session=session, refreshed=refreshed)


@app.post("/offboarding/{offboarding_id}/exit-interview")
async def offboarding_exit_interview_submit(
    request: Request,
    offboarding_id: str,
    conducted_by: str = Form(""),
    interview_date: str = Form(""),
    feedback_summary: str = Form(""),
    strengths: str = Form(""),
    improvements: str = Form(""),
    rehire_eligible: str = Form(""),
    notes: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    allowed, role, _ = _require_hr_or_admin(session, repo)
    if not allowed:
        return _redirect_with_flash("/", "Access denied.", "error", session=session, refreshed=refreshed)

    svc = _offboarding_service(repo)
    try:
        svc.save_exit_interview(
            offboarding_id,
            conducted_by=conducted_by,
            interview_date=interview_date,
            feedback_summary=feedback_summary,
            strengths=strengths,
            improvements=improvements,
            rehire_eligible=rehire_eligible,
            notes=notes,
            actor_email=session.email,
            actor_role=role,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{offboarding_id}", str(exc), "error", session=session, refreshed=refreshed)
    return _redirect_with_flash(f"/offboarding/{offboarding_id}", "Exit interview saved.", "success", session=session, refreshed=refreshed)


@app.post("/offboarding/{offboarding_id}/certificate/generate")
async def offboarding_certificate_generate(
    request: Request,
    offboarding_id: str,
    intern_name: str = Form(""),
    position: str = Form(""),
    department: str = Form(""),
    start_date: str = Form(""),
    end_date: str = Form(""),
    duration_text: str = Form(""),
    issue_date: str = Form(""),
    pronoun: str = Form(""),
    body_paragraph_1: str = Form(""),
    body_paragraph_2: str = Form(""),
    signatory_name: str = Form("Kartik Kharbanda"),
    signatory_title: str = Form("Co-founder & Director"),
    change_reason: str = Form("Certificate generated"),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    allowed, role, _ = _require_hr_or_admin(session, repo)
    if not allowed:
        return _redirect_with_flash("/", "Access denied.", "error", session=session, refreshed=refreshed)

    base_url = str(request.base_url).rstrip("/")
    svc = _offboarding_service(repo)
    try:
        cert = svc.generate_or_regenerate_certificate(
            offboarding_id,
            base_url=base_url,
            actor_email=session.email,
            actor_role=role,
            intern_name=intern_name,
            position=position,
            department=department,
            start_date=start_date,
            end_date=end_date,
            duration_text=duration_text,
            issue_date=issue_date,
            pronoun=pronoun,
            body_paragraph_1=body_paragraph_1,
            body_paragraph_2=body_paragraph_2,
            signatory_name=signatory_name,
            signatory_title=signatory_title,
            change_reason=change_reason,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{offboarding_id}", str(exc), "error", session=session, refreshed=refreshed)
    return _redirect_with_flash(
        f"/offboarding/{offboarding_id}",
        f"Certificate {cert.get('cert_no')} (v{cert.get('version_number')}) generated! Preview and approve before sending.",
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.get("/offboarding/{offboarding_id}/certificate/preview", response_class=HTMLResponse)
def offboarding_certificate_preview(request: Request, offboarding_id: str, embed: int = 0) -> Response:
    import base64
    from certificate_gen import (
        article_for,
        format_cert_date,
        get_certificate_asset_paths,
        make_styled_qr_png,
        normalize_display_name,
        pronoun_forms,
    )

    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    allowed, _, _ = _require_hr_or_admin(session, repo)
    if not allowed:
        raise HTTPException(status_code=403, detail="Access denied.")

    svc = _offboarding_service(repo)
    detail = svc.get_detail(offboarding_id)
    if not detail or not detail["certificate"]:
        raise HTTPException(status_code=404, detail="Certificate not generated yet.")
    cert = detail["certificate"]

    qr_target = cert.get("validation_url") or f"{str(request.base_url).rstrip('/')}/validate/{cert['cert_no']}"
    qr_b64 = base64.b64encode(make_styled_qr_png(qr_target, size_px=420)).decode("ascii")
    assets = get_certificate_asset_paths()

    return templates.TemplateResponse(
        request=request,
        name="certificate_preview.html",
        context={
            "cert": cert,
            "display_name": normalize_display_name(cert.get("intern_name")),
            "pronoun_forms": pronoun_forms(cert.get("pronoun")),
            "role_article": article_for(cert.get("position")),
            "issue_date_formatted": format_cert_date(cert.get("issue_date")),
            "qr_b64": qr_b64,
            "has_seal": bool(assets["seal"]),
            "has_signature": bool(assets["signature"]),
            "embed_mode": bool(embed),
        },
    )


@app.get("/offboarding/{offboarding_id}/certificate/pdf")
def offboarding_certificate_pdf(request: Request, offboarding_id: str, version: int | None = None) -> Response:
    session, repo, _ = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    allowed, _, _ = _require_hr_or_admin(session, repo)
    if not allowed:
        raise HTTPException(status_code=403, detail="Access denied.")

    svc = _offboarding_service(repo)
    try:
        pdf_bytes, fname = svc.get_certificate_pdf_bytes(offboarding_id, version=version)
    except (CMSValidationError, CMSDatabaseError) as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{fname}"'},
    )


@app.post("/offboarding/{offboarding_id}/certificate/review")
async def offboarding_certificate_review(
    request: Request,
    offboarding_id: str,
    decision: str = Form("approve"),
    notes: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    allowed, role, _ = _require_hr_or_admin(session, repo)
    if not allowed:
        return _redirect_with_flash("/", "Access denied.", "error", session=session, refreshed=refreshed)

    svc = _offboarding_service(repo)
    try:
        svc.review_certificate(
            offboarding_id,
            decision=decision,
            notes=notes,
            actor_email=session.email,
            actor_role=role,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{offboarding_id}", str(exc), "error", session=session, refreshed=refreshed)
    msg = "Certificate approved and ready to email!" if decision == "approve" else "Corrections requested."
    return _redirect_with_flash(f"/offboarding/{offboarding_id}", msg, "success", session=session, refreshed=refreshed)


@app.post("/offboarding/{offboarding_id}/certificate/send")
async def offboarding_certificate_send(
    request: Request,
    offboarding_id: str,
    allow_retry: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    allowed, role, _ = _require_hr_or_admin(session, repo)
    if not allowed:
        return _redirect_with_flash("/", "Access denied.", "error", session=session, refreshed=refreshed)

    svc = _offboarding_service(repo)
    try:
        email_status, err_msg = svc.send_certificate_email_to_intern(
            offboarding_id,
            actor_email=session.email,
            actor_role=role,
            allow_retry=(allow_retry == "1"),
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{offboarding_id}", str(exc), "error", session=session, refreshed=refreshed)

    if email_status == "sent":
        return _redirect_with_flash(f"/offboarding/{offboarding_id}", "Certificate PDF emailed to the intern!", "success", session=session, refreshed=refreshed)
    if email_status == "smtp_not_configured":
        return _redirect_with_flash(f"/offboarding/{offboarding_id}", "Logged as smtp_not_configured: set SMTP_HOST, SMTP_USER, and SMTP_PASS in cms/.env, then retry.", "info", session=session, refreshed=refreshed)
    return _redirect_with_flash(f"/offboarding/{offboarding_id}", f"Email failed: {err_msg}", "error", session=session, refreshed=refreshed)


@app.post("/offboarding/{offboarding_id}/complete")
async def offboarding_complete_submit(request: Request, offboarding_id: str) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()
    _, is_admin, _ = _get_role_info(session, repo)
    if not is_admin:
        return _redirect_with_flash(f"/offboarding/{offboarding_id}", "Only Admin can finalize offboarding.", "error", session=session, refreshed=refreshed)

    svc = _offboarding_service(repo)
    try:
        svc.complete_offboarding(offboarding_id, actor_email=session.email, actor_role="admin")
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(f"/offboarding/{offboarding_id}", str(exc), "error", session=session, refreshed=refreshed)
    return _redirect_with_flash(f"/offboarding/{offboarding_id}", "Offboarding completed! Intern archived as Former Intern.", "success", session=session, refreshed=refreshed)


# ----------------------------------------------------------------------------
# Public QR Certificate Validator (NO private email leaked)
# ----------------------------------------------------------------------------
def _lookup_public_certificate(cert_no: str) -> dict[str, Any] | None:
    if not settings.is_configured:
        return None
    try:
        client = get_base_client()
        res = client.rpc("verify_certificate", {"p_cert_no": cert_no.strip()}).execute()
        rows = res.data or []
        return rows[0] if rows else None
    except Exception:
        return None


@app.get("/validate/{cert_no}", response_class=HTMLResponse)
def validate_certificate_page(request: Request, cert_no: str) -> Response:
    from certificate_gen import format_cert_date, format_short_date

    cert = _lookup_public_certificate(cert_no)
    tenure_display = "—"
    issue_date_display = "—"
    if cert:
        if cert.get("start_date") or cert.get("end_date"):
            tenure_display = f"{format_short_date(cert.get('start_date'))} – {format_short_date(cert.get('end_date'))}"
            if cert.get("duration_text"):
                tenure_display += f" ({cert['duration_text']})"
        issue_date_display = format_cert_date(cert.get("issue_date"))

    return templates.TemplateResponse(
        request=request,
        name="certificate_validate.html",
        context={
            "cert": cert,
            "cert_no": cert_no,
            "tenure_display": tenure_display,
            "issue_date_display": issue_date_display,
        },
    )


@app.get("/api/public/certificates/{cert_no}")
def api_public_certificate_validate(cert_no: str) -> JSONResponse:
    cert = _lookup_public_certificate(cert_no)
    if not cert:
        return _public_cors_json({"valid": False, "error": "Certificate not found."}, status_code=404)
    return _public_cors_json({"valid": cert.get("status") != "revoked", "certificate": cert})
