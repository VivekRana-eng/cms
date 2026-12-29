# PulseCMS — Dynamic Headless CMS Dashboard (FastAPI + Supabase)

A modern, modular Content Management System built with **FastAPI**, **Jinja2**, and the official **`supabase`** Python client library, backed by **Supabase PostgreSQL**, **Supabase Auth**, and **Supabase Storage**.

Designed for **dynamic websites** where pages aren't hardcoded upfront — content is organized cleanly by **Categories / Website Sections** (`About the Company`, `Staff`, `Projects`, `Services`, `Contact`, plus any custom category), and every section or dynamic page can hold any mix of **Text, Headings, Images, Videos, Cards, Buttons, and Contact Info**.

## Key Features

- **Dynamic Website Sections (`/sections/{slug}`):**
  - Pre-seeded starter categories: **About the Company**, **Staff**, **Projects**, **Services**, and **Contact** (plus add unlimited custom categories from `/categories`).
  - Inside each section, manage **Text, Headings, Images, Videos (upload or YouTube/Vimeo/Loom/MP4 URL), Cards/Items, Buttons, and Contact Info**.
  - Reorder blocks (`↑` / `↓`), toggle Draft/Published, filter by type, search, and copy the live JSON API URL.
- **Dynamic Pages Builder (`/pages`):**
  - No hardcoded pre-defined pages — click **+ Add New Page** anytime to create a page with auto-slug and SEO meta.
  - Stack and reorder flexible blocks (headings, text, images, videos, cards, buttons, contact info) and preview live (`/pages/{id}/preview`).
- **Media Library — Images, Videos & Docs (`/media`):**
  - Filter tabs: **All**, **Images**, **Videos**, **Docs** + category filter & search.
  - Drag-and-drop upload to Supabase Storage (`media` bucket) **plus "Add Video / Media URL"** for YouTube, Vimeo, Loom, or large MP4s (ideal for Vercel serverless limits).
  - Shared **Image + Video Media Picker Modal** inside the Post Editor, Section Workspace, and Page Builder.
- **Text & Copy Library (`/text-blocks`):** Search and edit all text/copy/contact blocks across categories in one view.
- **Blog Posts (`/posts`):** Full CRUD Markdown editor with live split-pane preview, slug auto-generation, categories, Draft/Published toggle, and featured images.
- **Public Read-Only Headless JSON API** (CORS-enabled for your frontend website):
  - `GET /api/public/overview` — categories & published pages
  - `GET /api/public/sections/{category_slug}` — published blocks & media for a section (`about`, `staff`, `projects`, `services`, `contact`, etc.)
  - `GET /api/public/pages` — list published pages
  - `GET /api/public/pages/{slug}` — single published page + ordered published blocks
  - `GET /api/public/media?type=image|video&category=...` — public media list

---

## Database Setup / Upgrade (Supabase SQL Editor)

- **Upgrading an existing PulseCMS database (keeps all existing data!):**
  Run [`supabase/migrations/20261229113000_dynamic_cms_upgrade.sql`](supabase/migrations/20261229113000_dynamic_cms_upgrade.sql) in **Supabase Dashboard → SQL Editor → New query**.
- **Fresh new Supabase project:**
  Run [`supabase/schema.sql`](supabase/schema.sql) in **Supabase Dashboard → SQL Editor → New query**.

Then create an admin user under **Authentication → Users** (check **Auto Confirm User**).

---

## Local Development

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env   # add SUPABASE_URL, SUPABASE_KEY, SESSION_SECRET
uvicorn app:app --reload --port 8080
```

Open `http://127.0.0.1:8080`.

---

## Vercel Deployment Environment Variables

In **Vercel → Project Settings → Environment Variables**, add:

| Key | Value |
| --- | --- |
| `SUPABASE_URL` | `https://your-project-ref.supabase.co` |
| `SUPABASE_KEY` | Your Supabase `anon` / `sb_publishable_...` key |
| `SUPABASE_STORAGE_BUCKET` | `media` |
| `COOKIE_SECURE` | `true` |
| `SESSION_SECRET` | Strong random string (`python -c "import secrets; print(secrets.token_urlsafe(48))"`) |

Redeploy after saving.

---

## Running Tests

```powershell
.venv\Scripts\python.exe -m pytest -v
```
