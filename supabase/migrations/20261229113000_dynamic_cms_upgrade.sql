-- ============================================================================
-- PulseCMS Dynamic Upgrade Migration (Additive & Idempotent)
-- ============================================================================
-- Adds dynamic Pages, flexible Content Blocks (text, heading, image, video,
-- card, button, contact_info), category-based website sections (About, Staff,
-- Projects, Services, Contact), and upgraded Media Library (images + videos +
-- external video URLs).
--
-- Safe to run on an existing PulseCMS database (keeps all existing data!).
-- Run in Supabase Dashboard -> SQL Editor -> New Query.
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ----------------------------------------------------------------------------
-- 1. Upgrade categories table (safe additive columns)
-- ----------------------------------------------------------------------------
ALTER TABLE public.categories
    ADD COLUMN IF NOT EXISTS description TEXT DEFAULT '',
    ADD COLUMN IF NOT EXISTS section_type TEXT NOT NULL DEFAULT 'general',
    ADD COLUMN IF NOT EXISTS sort_order INT NOT NULL DEFAULT 0;

-- Seed the 5 core dynamic website categories (idempotent)
INSERT INTO public.categories (name, slug, description, section_type, sort_order)
VALUES
    ('About the Company', 'about', 'Company story, mission, vision, milestones, photos, and intro videos.', 'company', 1),
    ('Staff', 'staff', 'Team members, leadership profiles, roles, bios, portraits, and intro videos.', 'staff', 2),
    ('Projects', 'projects', 'Portfolio items, case studies, screenshots, demos, and project videos.', 'projects', 3),
    ('Services', 'services', 'Core offerings, service descriptions, visuals, and explainer videos.', 'services', 4),
    ('Contact', 'contact', 'Office addresses, emails, phone numbers, map embeds, and social links.', 'contact', 5)
ON CONFLICT (slug) DO UPDATE SET
    description = COALESCE(NULLIF(public.categories.description, ''), EXCLUDED.description),
    section_type = COALESCE(NULLIF(public.categories.section_type, 'general'), EXCLUDED.section_type),
    sort_order = CASE WHEN public.categories.sort_order = 0 THEN EXCLUDED.sort_order ELSE public.categories.sort_order END;

-- ----------------------------------------------------------------------------
-- 2. Upgrade media table for Images, Videos & External Video URLs
-- ----------------------------------------------------------------------------
ALTER TABLE public.media
    ADD COLUMN IF NOT EXISTS media_type TEXT NOT NULL DEFAULT 'image',
    ADD COLUMN IF NOT EXISTS category TEXT REFERENCES public.categories(slug)
        ON UPDATE CASCADE
        ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS mime_type TEXT,
    ADD COLUMN IF NOT EXISTS alt_text TEXT DEFAULT '',
    ADD COLUMN IF NOT EXISTS caption TEXT DEFAULT '',
    ADD COLUMN IF NOT EXISTS is_external BOOLEAN NOT NULL DEFAULT false;

-- Add CHECK constraint on media_type only if not already present
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'media_media_type_check'
    ) THEN
        ALTER TABLE public.media
            ADD CONSTRAINT media_media_type_check
            CHECK (media_type IN ('image', 'video', 'document', 'other'));
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_media_type ON public.media (media_type);
CREATE INDEX IF NOT EXISTS idx_media_category ON public.media (category);

-- ----------------------------------------------------------------------------
-- 3. Create dynamic pages table (starts empty — add pages on demand)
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

CREATE INDEX IF NOT EXISTS idx_pages_status ON public.pages (status);
CREATE INDEX IF NOT EXISTS idx_pages_category ON public.pages (category);
CREATE INDEX IF NOT EXISTS idx_pages_sort_order ON public.pages (sort_order, updated_at DESC);

-- ----------------------------------------------------------------------------
-- 4. Create flexible content_blocks table
--    Powers text, images, videos, cards, buttons & contact info inside
--    BOTH dynamic Pages AND Categories/Sections.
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

CREATE INDEX IF NOT EXISTS idx_blocks_page_id ON public.content_blocks (page_id, sort_order);
CREATE INDEX IF NOT EXISTS idx_blocks_category ON public.content_blocks (category, sort_order);
CREATE INDEX IF NOT EXISTS idx_blocks_type ON public.content_blocks (block_type);
CREATE INDEX IF NOT EXISTS idx_blocks_status ON public.content_blocks (status);

-- ----------------------------------------------------------------------------
-- 5. updated_at triggers for pages & content_blocks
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
    BEFORE UPDATE ON public.pages
    FOR EACH ROW
    EXECUTE FUNCTION public.handle_updated_at();

DROP TRIGGER IF EXISTS set_content_blocks_updated_at ON public.content_blocks;
CREATE TRIGGER set_content_blocks_updated_at
    BEFORE UPDATE ON public.content_blocks
    FOR EACH ROW
    EXECUTE FUNCTION public.handle_updated_at();

-- ----------------------------------------------------------------------------
-- 6. Grants & Row Level Security (RLS)
-- ----------------------------------------------------------------------------
ALTER TABLE public.pages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.content_blocks ENABLE ROW LEVEL SECURITY;

GRANT USAGE ON SCHEMA public TO anon, authenticated;

GRANT SELECT ON public.pages TO anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.pages TO authenticated;

GRANT SELECT ON public.content_blocks TO anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.content_blocks TO authenticated;

-- Also ensure media table grants allow UPDATE (for editing captions/categories)
GRANT UPDATE ON public.media TO authenticated;

-- Pages policies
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

-- Content blocks policies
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

-- Media update policy (for editing alt_text, caption, category)
DROP POLICY IF EXISTS "Authenticated users can update media metadata" ON public.media;
CREATE POLICY "Authenticated users can update media metadata"
    ON public.media FOR UPDATE TO authenticated USING (true) WITH CHECK (true);

-- Refresh PostgREST schema cache
NOTIFY pgrst, 'reload schema';

-- Quick verification output
SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'public'
  AND table_name IN ('categories', 'posts', 'media', 'pages', 'content_blocks')
ORDER BY table_name;
