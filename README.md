# PulseCMS — Python + FastAPI + Supabase CMS Dashboard

A modern Content Management System (CMS) web dashboard built with **FastAPI**, **Jinja2**, and the official **`supabase`** Python client library, backed by **Supabase PostgreSQL**, **Supabase Auth**, and **Supabase Storage**.

## Features

- **Overview Dashboard:** Live KPI cards (Total Posts, Published Posts, Drafts, Total Categories), publish ratio bar, recent posts table, and recent media preview strip.
- **Full Content Management (CRUD):**
  - Searchable, filterable Posts table (search by title, slug, or author; filter by status and category).
  - Create & Edit editor with a split-pane **Markdown editor**, formatting toolbar, live preview, word/char counter, **slug auto-generation** (with lock on edit & manual regenerate button), category dropdown, and Draft/Published segmented toggle.
  - Read-only sanitized **Post Preview** page.
  - Custom confirmation modal for all deletions.
- **Categories Management:** Create, edit (with automatic `ON UPDATE CASCADE` to linked posts), view post counts, and delete categories.
- **Media Library (Supabase Storage):** Drag-and-drop image upload directly to your Supabase Storage bucket (`media`), public URL copy-to-clipboard, full gallery view, deletion from both Storage and database, **plus an in-editor Media Picker & inline upload modal**.
- **Supabase Authentication + RLS:** Signed `HttpOnly` session cookies with automatic JWT token refresh and per-request JWT forwarding so PostgreSQL Row Level Security (RLS) works with your safe `anon` key.

---

## Project Structure

```text
cms/
├── app.py                  # FastAPI app, routes, session handling & Markdown rendering
├── db.py                   # Official Supabase Python client wrapper & CRUD repository
├── config.py               # Environment config loaded via python-dotenv
├── requirements.txt        # Python dependencies
├── .env.example            # Environment variable template
├── .gitignore
├── supabase/
│   └── schema.sql          # Tables, indexes, updated_at trigger, RLS & storage policies
├── templates/
│   ├── base.html           # Sidebar navigation shell, topbar, modals & toasts
│   ├── login.html          # Admin login screen (Supabase Auth)
│   ├── overview.html       # Metrics dashboard + recent posts
│   ├── posts.html          # Searchable, filterable posts table
│   ├── post_form.html      # Create/Edit post editor + media picker modal
│   ├── post_preview.html   # Sanitized Markdown preview page
│   ├── categories.html     # Categories CRUD management
│   └── media.html          # Drag-and-drop Supabase Storage media library
├── static/
│   ├── css/style.css       # Modern dashboard design system
│   └── js/app.js           # Slug generator, Markdown toolbar/preview, modals & uploads
└── tests/
    └── test_app.py         # Automated route, auth, validation & security tests
```

---

## Step-by-Step Setup

### 1. Create a Supabase Project

1. Go to [https://supabase.com](https://supabase.com) and sign in.
2. Click **New project**, pick an organization, set a project name and strong database password, choose your nearest region, and wait for provisioning (~1–2 minutes).

### 2. Run the Database Schema & RLS Policies

1. In your Supabase Dashboard, open **SQL Editor** → **New query**.
2. Copy the entire contents of [`supabase/schema.sql`](supabase/schema.sql) and paste it into the editor.
3. Click **Run**. This will create:
   - `public.categories`, `public.posts`, and `public.media` tables
   - Indexes and the automatic `updated_at` trigger on `posts`
   - Row Level Security (RLS) policies for tables and Storage
   - The public `media` Storage bucket (if your project allows SQL bucket creation)
   - Four starter categories (`General`, `Engineering`, `Product Updates`, `Tutorials`)

> **Tip:** Verify under **Storage** that a **Public** bucket named `media` exists. If not, click **New bucket**, name it `media`, toggle **Public bucket** ON, and click **Save**.

### 3. Create an Admin User in Supabase Auth

1. In your Supabase Dashboard, go to **Authentication** → **Users**.
2. Click **Add user** → **Create new user**.
3. Enter your admin **Email** and **Password**.
4. Check **Auto Confirm User** so you can sign in immediately.
5. *(Recommended for private CMS)* Go to **Authentication** → **Providers / Sign In** and disable public sign-ups so only users you manually create can log in.

### 4. Copy Your API Keys

Go to **Project Settings** → **API** (or **API Keys**) and copy:
- **Project URL** (`https://<your-ref>.supabase.co`)
- **`anon` `public` key** (safe to use because PulseCMS forwards the signed-in admin's JWT to enforce RLS)

### 5. Install Dependencies Locally

Create and activate a virtual environment, then install requirements:

```bash
# Windows (PowerShell)
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

```bash
# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 6. Configure `.env`

Copy `.env.example` to `.env`:

```bash
# Windows (PowerShell)
Copy-Item .env.example .env

# macOS / Linux
cp .env.example .env
```

Generate a strong session secret:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Update `.env`:

```env
SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_KEY=your-supabase-anon-public-key
SUPABASE_STORAGE_BUCKET=media
SESSION_SECRET=your-generated-secret
COOKIE_SECURE=false
MAX_UPLOAD_MB=10
```

> Never commit `.env` to Git (it is already listed in `.gitignore`).

### 7. Start the Dashboard Locally

```bash
uvicorn app:app --reload
```

Open your browser at **http://127.0.0.1:8000** and sign in with the admin email and password you created in Step 3.

---

## Security Notes (RLS & Production)

- **RLS Design:** Public (`anon`) callers can only `SELECT` published posts, categories, and media metadata—great if you connect a public blog or frontend to the same Supabase database. All write operations (`INSERT`, `UPDATE`, `DELETE`) require an `authenticated` Supabase Auth session JWT.
- **Multi-role / Public Sign-up:** If you ever enable public sign-ups in the same Supabase project, tighten the `WITH CHECK` / `USING` clauses in `supabase/schema.sql` to verify an admin role (for example, `auth.jwt() -> 'app_metadata' ->> 'role' = 'admin'`).
- **HTTPS:** Set `COOKIE_SECURE=true` in `.env` when deploying behind HTTPS.
- **XSS Protection:** Post preview HTML is sanitized with `nh3` on the server and safely escaped in the live Markdown preview on the client.
- **Same-Origin Check:** State-changing `POST` requests validate the `Origin` header against the request host alongside `SameSite=Lax` cookies.

---

## Running Tests

The included test suite mocks Supabase calls so you can verify routes, authentication redirects, validation, and security locally without hitting a live database:

```bash
pytest -v
```
