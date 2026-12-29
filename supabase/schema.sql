-- ============================================================================
-- PulseCMS — Complete Supabase (PostgreSQL) Schema, Triggers, Indexes & RLS
-- ============================================================================
-- Supports dynamic website structure:
--   - categories (About the Company, Staff, Projects, Services, Contact, + custom)
--   - pages (dynamic pages — add new pages on demand, no hardcoded pages)
--   - content_blocks (text, heading, image, video, card, button, contact_info)
--   - media (images, videos, documents, and external video URLs)
--   - posts (articles / blog posts)
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ----------------------------------------------------------------------------
-- 1. Categories Table
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.categories (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL UNIQUE,
    slug TEXT NOT NULL UNIQUE,
    description TEXT DEFAULT '',
    section_type TEXT NOT NULL DEFAULT 'general',
    sort_order INT NOT NULL DEFAULT 0
);

-- ----------------------------------------------------------------------------
-- 2. Pages Table (Dynamic — starts empty, create pages from dashboard)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.pages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    category TEXT REFERENCES public.categories(slug)
        ON UPDATE CASCADE
        ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'published')),
    seo_title TEXT DEFAULT '',
    seo_description TEXT DEFAULT '',
    sort_order INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

-- ----------------------------------------------------------------------------
-- 3. Content Blocks Table (text, heading, image, video, card, button, contact)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.content_blocks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    page_id UUID REFERENCES public.pages(id)
        ON DELETE CASCADE,
    category TEXT REFERENCES public.categories(slug)
        ON UPDATE CASCADE
        ON DELETE SET NULL,
    block_type TEXT NOT NULL DEFAULT 'text'
        CHECK (block_type IN ('text', 'heading', 'image', 'video', 'card', 'button', 'contact_info')),
    title TEXT NOT NULL DEFAULT '',
    subtitle TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    media_url TEXT,
    thumbnail_url TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    sort_order INT NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'published'
        CHECK (status IN ('draft', 'published')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

-- ----------------------------------------------------------------------------
-- 4. Posts Table (Blog / Articles)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.posts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    content TEXT NOT NULL DEFAULT '',
    author TEXT NOT NULL DEFAULT 'Admin',
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'published')),
    category TEXT REFERENCES public.categories(slug)
        ON UPDATE CASCADE
        ON DELETE SET NULL,
    featured_image_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

-- ----------------------------------------------------------------------------
-- 5. Media Table (Images, Videos, Documents & External Video URLs)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.media (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    file_name TEXT NOT NULL,
    file_url TEXT NOT NULL,
    media_type TEXT NOT NULL DEFAULT 'image'
        CHECK (media_type IN ('image', 'video', 'document', 'other')),
    category TEXT REFERENCES public.categories(slug)
        ON UPDATE CASCADE
        ON DELETE SET NULL,
    mime_type TEXT,
    alt_text TEXT DEFAULT '',
    caption TEXT DEFAULT '',
    is_external BOOLEAN NOT NULL DEFAULT false,
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

-- ----------------------------------------------------------------------------
-- 6. Indexes
-- ----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_pages_status ON public.pages (status);
CREATE INDEX IF NOT EXISTS idx_pages_category ON public.pages (category);
CREATE INDEX IF NOT EXISTS idx_pages_sort_order ON public.pages (sort_order, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_blocks_page_id ON public.content_blocks (page_id, sort_order);
CREATE INDEX IF NOT EXISTS idx_blocks_category ON public.content_blocks (category, sort_order);
CREATE INDEX IF NOT EXISTS idx_blocks_type ON public.content_blocks (block_type);
CREATE INDEX IF NOT EXISTS idx_blocks_status ON public.content_blocks (status);

CREATE INDEX IF NOT EXISTS idx_posts_status ON public.posts (status);
CREATE INDEX IF NOT EXISTS idx_posts_category ON public.posts (category);
CREATE INDEX IF NOT EXISTS idx_posts_created_at ON public.posts (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_posts_updated_at ON public.posts (updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_media_type ON public.media (media_type);
CREATE INDEX IF NOT EXISTS idx_media_category ON public.media (category);
CREATE INDEX IF NOT EXISTS idx_media_uploaded_at ON public.media (uploaded_at DESC);

-- ----------------------------------------------------------------------------
-- 7. Automatic updated_at Trigger
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.handle_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at = timezone('utc', now());
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS set_pages_updated_at ON public.pages;
CREATE TRIGGER set_pages_updated_at
    BEFORE UPDATE ON public.pages FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at();

DROP TRIGGER IF EXISTS set_content_blocks_updated_at ON public.content_blocks;
CREATE TRIGGER set_content_blocks_updated_at
    BEFORE UPDATE ON public.content_blocks FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at();

DROP TRIGGER IF EXISTS set_posts_updated_at ON public.posts;
CREATE TRIGGER set_posts_updated_at
    BEFORE UPDATE ON public.posts FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at();

-- ----------------------------------------------------------------------------
-- 8. Row Level Security (RLS) & Explicit Grants
-- ----------------------------------------------------------------------------
ALTER TABLE public.categories ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.pages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.content_blocks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.posts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.media ENABLE ROW LEVEL SECURITY;

GRANT USAGE ON SCHEMA public TO anon, authenticated;

GRANT SELECT ON public.categories TO anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.categories TO authenticated;

GRANT SELECT ON public.pages TO anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.pages TO authenticated;

GRANT SELECT ON public.content_blocks TO anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.content_blocks TO authenticated;

GRANT SELECT ON public.posts TO anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.posts TO authenticated;

GRANT SELECT ON public.media TO anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.media TO authenticated;

-- Categories
DROP POLICY IF EXISTS "Public can read categories" ON public.categories;
CREATE POLICY "Public can read categories"
    ON public.categories FOR SELECT TO anon, authenticated USING (true);
DROP POLICY IF EXISTS "Authenticated users can insert categories" ON public.categories;
CREATE POLICY "Authenticated users can insert categories"
    ON public.categories FOR INSERT TO authenticated WITH CHECK (true);
DROP POLICY IF EXISTS "Authenticated users can update categories" ON public.categories;
CREATE POLICY "Authenticated users can update categories"
    ON public.categories FOR UPDATE TO authenticated USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS "Authenticated users can delete categories" ON public.categories;
CREATE POLICY "Authenticated users can delete categories"
    ON public.categories FOR DELETE TO authenticated USING (true);

-- Pages
DROP POLICY IF EXISTS "Public can read published pages" ON public.pages;
CREATE POLICY "Public can read published pages"
    ON public.pages FOR SELECT TO anon USING (status = 'published');
DROP POLICY IF EXISTS "Authenticated users can read all pages" ON public.pages;
CREATE POLICY "Authenticated users can read all pages"
    ON public.pages FOR SELECT TO authenticated USING (true);
DROP POLICY IF EXISTS "Authenticated users can insert pages" ON public.pages;
CREATE POLICY "Authenticated users can insert pages"
    ON public.pages FOR INSERT TO authenticated WITH CHECK (true);
DROP POLICY IF EXISTS "Authenticated users can update pages" ON public.pages;
CREATE POLICY "Authenticated users can update pages"
    ON public.pages FOR UPDATE TO authenticated USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS "Authenticated users can delete pages" ON public.pages;
CREATE POLICY "Authenticated users can delete pages"
    ON public.pages FOR DELETE TO authenticated USING (true);

-- Content blocks
DROP POLICY IF EXISTS "Public can read published blocks" ON public.content_blocks;
CREATE POLICY "Public can read published blocks"
    ON public.content_blocks FOR SELECT TO anon USING (status = 'published');
DROP POLICY IF EXISTS "Authenticated users can read all blocks" ON public.content_blocks;
CREATE POLICY "Authenticated users can read all blocks"
    ON public.content_blocks FOR SELECT TO authenticated USING (true);
DROP POLICY IF EXISTS "Authenticated users can insert blocks" ON public.content_blocks;
CREATE POLICY "Authenticated users can insert blocks"
    ON public.content_blocks FOR INSERT TO authenticated WITH CHECK (true);
DROP POLICY IF EXISTS "Authenticated users can update blocks" ON public.content_blocks;
CREATE POLICY "Authenticated users can update blocks"
    ON public.content_blocks FOR UPDATE TO authenticated USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS "Authenticated users can delete blocks" ON public.content_blocks;
CREATE POLICY "Authenticated users can delete blocks"
    ON public.content_blocks FOR DELETE TO authenticated USING (true);

-- Posts
DROP POLICY IF EXISTS "Public can read published posts" ON public.posts;
CREATE POLICY "Public can read published posts"
    ON public.posts FOR SELECT TO anon USING (status = 'published');
DROP POLICY IF EXISTS "Authenticated users can read all posts" ON public.posts;
CREATE POLICY "Authenticated users can read all posts"
    ON public.posts FOR SELECT TO authenticated USING (true);
DROP POLICY IF EXISTS "Authenticated users can insert posts" ON public.posts;
CREATE POLICY "Authenticated users can insert posts"
    ON public.posts FOR INSERT TO authenticated WITH CHECK (true);
DROP POLICY IF EXISTS "Authenticated users can update posts" ON public.posts;
CREATE POLICY "Authenticated users can update posts"
    ON public.posts FOR UPDATE TO authenticated USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS "Authenticated users can delete posts" ON public.posts;
CREATE POLICY "Authenticated users can delete posts"
    ON public.posts FOR DELETE TO authenticated USING (true);

-- Media
DROP POLICY IF EXISTS "Public can read media metadata" ON public.media;
CREATE POLICY "Public can read media metadata"
    ON public.media FOR SELECT TO anon, authenticated USING (true);
DROP POLICY IF EXISTS "Authenticated users can insert media metadata" ON public.media;
CREATE POLICY "Authenticated users can insert media metadata"
    ON public.media FOR INSERT TO authenticated WITH CHECK (true);
DROP POLICY IF EXISTS "Authenticated users can update media metadata" ON public.media;
CREATE POLICY "Authenticated users can update media metadata"
    ON public.media FOR UPDATE TO authenticated USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS "Authenticated users can delete media metadata" ON public.media;
CREATE POLICY "Authenticated users can delete media metadata"
    ON public.media FOR DELETE TO authenticated USING (true);

-- ----------------------------------------------------------------------------
-- 9. Storage Bucket ("media") & Policies
-- ----------------------------------------------------------------------------
INSERT INTO storage.buckets (id, name, public)
VALUES ('media', 'media', true)
ON CONFLICT (id) DO NOTHING;

DROP POLICY IF EXISTS "Public can view media files" ON storage.objects;
CREATE POLICY "Public can view media files"
    ON storage.objects FOR SELECT TO anon, authenticated USING (bucket_id = 'media');
DROP POLICY IF EXISTS "Authenticated users can upload media files" ON storage.objects;
CREATE POLICY "Authenticated users can upload media files"
    ON storage.objects FOR INSERT TO authenticated WITH CHECK (bucket_id = 'media');
DROP POLICY IF EXISTS "Authenticated users can update media files" ON storage.objects;
CREATE POLICY "Authenticated users can update media files"
    ON storage.objects FOR UPDATE TO authenticated USING (bucket_id = 'media') WITH CHECK (bucket_id = 'media');
DROP POLICY IF EXISTS "Authenticated users can delete media files" ON storage.objects;
CREATE POLICY "Authenticated users can delete media files"
    ON storage.objects FOR DELETE TO authenticated USING (bucket_id = 'media');

-- ----------------------------------------------------------------------------
-- 10. Starter Dynamic Categories (No pre-defined pages — add pages in CMS)
-- ----------------------------------------------------------------------------
INSERT INTO public.categories (name, slug, description, section_type, sort_order)
VALUES
    ('About the Company', 'about', 'Company story, mission, vision, milestones, photos, and intro videos.', 'company', 1),
    ('Staff', 'staff', 'Team members, leadership profiles, roles, bios, portraits, and intro videos.', 'staff', 2),
    ('Projects', 'projects', 'Portfolio items, case studies, screenshots, demos, and project videos.', 'projects', 3),
    ('Services', 'services', 'Core offerings, service descriptions, visuals, and explainer videos.', 'services', 4),
    ('Contact', 'contact', 'Office addresses, emails, phone numbers, map embeds, and social links.', 'contact', 5)
ON CONFLICT (slug) DO NOTHING;

NOTIFY pgrst, 'reload schema';
