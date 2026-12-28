"""PulseCMS — FastAPI Web Dashboard backed by Supabase (PostgreSQL + Auth + Storage)."""

from __future__ import annotations

import html
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlparse

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from config import settings
from db import (
    AuthSession,
    CMSAuthError,
    CMSDatabaseError,
    CMSRepository,
    CMSValidationError,
    get_authenticated_client,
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
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


# ----------------------------------------------------------------------------
# Template Filters
# ----------------------------------------------------------------------------
def format_datetime(value: str | None, fmt: str = "%b %d, %Y · %H:%M") -> str:
    """Format ISO-8601 timestamps from Supabase into readable dates."""
    if not value:
        return "—"
    try:
        cleaned = str(value).replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        return dt.strftime(fmt)
    except ValueError:
        return str(value)


def format_date_short(value: str | None) -> str:
    """Format ISO-8601 timestamps as short dates."""
    return format_datetime(value, fmt="%b %d, %Y")


def render_markdown_safe(source: str | None) -> str:
    """Render Markdown to sanitized HTML to prevent XSS in post previews."""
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
    """Protect cookie-authenticated POST endpoints from cross-site requests."""
    origin = request.headers.get("origin")
    if not origin:
        return
    origin_host = urlparse(origin).netloc
    request_host = request.headers.get("host", "")
    if origin_host and request_host and origin_host != request_host:
        raise HTTPException(status_code=403, detail="Cross-origin request rejected.")


def _resolve_auth(request: Request) -> tuple[AuthSession | None, CMSRepository | None, bool]:
    """Return (session, repo, needs_cookie_refresh)."""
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


def _render(
    request: Request,
    template_name: str,
    context: dict[str, Any],
    *,
    session: AuthSession | None = None,
    refreshed: bool = False,
    status_code: int = 200,
    flash_override: dict[str, str] | None = None,
) -> HTMLResponse:
    flash, should_clear_flash = _pop_flash(request)
    if flash_override is not None:
        flash = flash_override

    base_context = {
        "request": request,
        "app_name": settings.app_name,
        "is_configured": settings.is_configured,
        "storage_bucket": settings.storage_bucket,
        "current_user": {"id": session.user_id, "email": session.email} if session else None,
        "flash": flash,
        "active_nav": context.get("active_nav", "overview"),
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


# ----------------------------------------------------------------------------
# Health Check
# ----------------------------------------------------------------------------
@app.get("/health")
async def health() -> JSONResponse:
    """Lightweight health and configuration check endpoint."""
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
                "error": "Supabase is not configured yet. Copy .env.example to .env and add your SUPABASE_URL and SUPABASE_KEY.",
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
        "metrics": {
            "total_posts": 0,
            "published_posts": 0,
            "draft_posts": 0,
            "total_categories": 0,
            "published_ratio": 0,
        },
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
            "metrics": data["metrics"],
            "recent_posts": data["recent_posts"],
            "recent_media": data["recent_media"],
            "categories_map": data["categories_map"],
            "error": error,
        },
        session=session,
        refreshed=refreshed,
    )


# ----------------------------------------------------------------------------
# Posts Management (List, Create, Edit, Preview, Delete)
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
            "posts": posts,
            "categories": categories,
            "categories_map": categories_map,
            "filter_q": q,
            "filter_status": status,
            "filter_category": category,
            "error": error,
        },
        session=session,
        refreshed=refreshed,
    )


@app.get("/posts/new", response_class=HTMLResponse)
async def new_post_form(request: Request) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    categories: list[dict[str, Any]] = []
    error: str | None = None
    try:
        categories = repo.list_categories()
    except CMSDatabaseError as exc:
        error = str(exc)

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
            "mode": "create",
            "post": post,
            "categories": categories,
            "error": error,
        },
        session=session,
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
        categories = []
        try:
            categories = repo.list_categories()
        except CMSDatabaseError:
            pass
        return _render(
            request,
            "post_form.html",
            {
                "page_title": "Create Post",
                "active_nav": "new_post",
                "mode": "create",
                "post": form_post,
                "categories": categories,
                "error": str(exc),
            },
            session=session,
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
            "mode": "edit",
            "post": post,
            "categories": categories,
            "error": None,
        },
        session=session,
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
        categories = []
        try:
            categories = repo.list_categories()
        except CMSDatabaseError:
            pass
        return _render(
            request,
            "post_form.html",
            {
                "page_title": "Edit Post",
                "active_nav": "posts",
                "mode": "edit",
                "post": form_post,
                "categories": categories,
                "error": str(exc),
            },
            session=session,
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
            "post": post,
            "category_name": categories_map.get(post.get("category") or "", post.get("category")),
        },
        session=session,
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
            "categories": categories,
            "error": error,
        },
        session=session,
        refreshed=refreshed,
    )


@app.post("/categories")
async def create_category(
    request: Request,
    name: str = Form(""),
    slug: str = Form(""),
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    try:
        created = repo.create_category(name=name, slug=slug)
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
) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    try:
        updated = repo.update_category(category_id=category_id, name=name, slug=slug)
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
        "Category deleted. Any linked posts are now uncategorized.",
        "success",
        session=session,
        refreshed=refreshed,
    )


# ----------------------------------------------------------------------------
# Media Library & Storage Upload
# ----------------------------------------------------------------------------
@app.get("/media", response_class=HTMLResponse)
async def media_page(request: Request) -> Response:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login()

    media_items: list[dict[str, Any]] = []
    error: str | None = None
    try:
        media_items = repo.list_media()
    except CMSDatabaseError as exc:
        error = str(exc)

    return _render(
        request,
        "media.html",
        {
            "page_title": "Media Library",
            "active_nav": "media",
            "media_items": media_items,
            "max_upload_mb": settings.max_upload_bytes // (1024 * 1024),
            "error": error,
        },
        session=session,
        refreshed=refreshed,
    )


@app.post("/media/upload")
async def media_upload(request: Request, file: UploadFile = File(...)) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    try:
        content = await file.read(settings.max_upload_bytes + 1)
        uploaded = repo.upload_media(
            filename=file.filename or "upload.png",
            content=content,
            content_type=file.content_type,
        )
    except (CMSValidationError, CMSDatabaseError) as exc:
        return _redirect_with_flash(
            "/media", str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        "/media",
        f'Uploaded "{uploaded.get("file_name", file.filename)}".',
        "success",
        session=session,
        refreshed=refreshed,
    )


@app.post("/media/{media_id}/delete")
async def media_delete(request: Request, media_id: str) -> RedirectResponse:
    _require_same_origin(request)
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return _redirect_to_login("Your session expired. Please sign in again.", "error")

    try:
        repo.delete_media(media_id)
    except CMSDatabaseError as exc:
        return _redirect_with_flash(
            "/media", str(exc), "error", session=session, refreshed=refreshed
        )

    return _redirect_with_flash(
        "/media", "Media file deleted.", "success", session=session, refreshed=refreshed
    )


# ----------------------------------------------------------------------------
# Lightweight JSON API for Post Editor Media Picker & Inline Uploads
# ----------------------------------------------------------------------------
@app.get("/api/media")
async def api_list_media(request: Request) -> JSONResponse:
    session, repo, refreshed = _resolve_auth(request)
    if not session or not repo:
        return JSONResponse({"error": "Authentication required."}, status_code=401)
    try:
        items = repo.list_media()
    except CMSDatabaseError as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)
    response = JSONResponse({"items": items})
    if refreshed:
        _set_session_cookie(response, session)
    return response


@app.post("/api/media/upload")
async def api_upload_media(request: Request, file: UploadFile = File(...)) -> JSONResponse:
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
        )
    except CMSValidationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except CMSDatabaseError as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)

    response = JSONResponse({"item": item}, status_code=201)
    if refreshed:
        _set_session_cookie(response, session)
    return response
