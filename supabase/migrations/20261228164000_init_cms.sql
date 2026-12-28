-- ============================================================================
-- PulseCMS — Supabase (PostgreSQL) Schema, Triggers, Indexes & RLS Policies
-- ============================================================================
-- Run this entire script in your Supabase Dashboard -> SQL Editor -> New Query.
-- Before or after running this script, create a PUBLIC Storage bucket named
-- "media" (Storage -> New bucket -> Name: media -> Public bucket: ON).
-- ============================================================================

-- Enable pgcrypto for gen_random_uuid() (usually already enabled on Supabase)
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ----------------------------------------------------------------------------
-- 1. Categories Table
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.categories (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL UNIQUE,
    slug TEXT NOT NULL UNIQUE
);

-- ----------------------------------------------------------------------------
-- 2. Posts Table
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
-- 3. Media Table
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.media (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    file_name TEXT NOT NULL,
    file_url TEXT NOT NULL,
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

-- ----------------------------------------------------------------------------
-- 4. Indexes for Search, Filtering & Sorting
-- ----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_posts_status ON public.posts (status);
CREATE INDEX IF NOT EXISTS idx_posts_category ON public.posts (category);
CREATE INDEX IF NOT EXISTS idx_posts_created_at ON public.posts (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_posts_updated_at ON public.posts (updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_media_uploaded_at ON public.media (uploaded_at DESC);

-- ----------------------------------------------------------------------------
-- 5. Automatic updated_at Trigger for posts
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

DROP TRIGGER IF EXISTS set_posts_updated_at ON public.posts;
CREATE TRIGGER set_posts_updated_at
    BEFORE UPDATE ON public.posts
    FOR EACH ROW
    EXECUTE FUNCTION public.handle_updated_at();

-- ----------------------------------------------------------------------------
-- 6. Row Level Security (RLS)
-- ----------------------------------------------------------------------------
-- This CMS authenticates admins with Supabase Auth and forwards their JWT
-- on every request. Therefore:
--   - Anonymous (public) users can read published posts & categories only
--     (helpful if you connect a public frontend/blog to the same database).
--   - Authenticated users (your CMS admins) have full CRUD access.
--
-- Note: If you allow public sign-ups in Supabase Auth, restrict these
-- policies further (e.g. check an admin role claim or profiles.is_admin).
-- Disable "Confirm email" / "Allow new users to sign up" in Authentication
-- settings for a private admin-only CMS.
-- ----------------------------------------------------------------------------

ALTER TABLE public.categories ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.posts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.media ENABLE ROW LEVEL SECURITY;

-- Explicit table & schema grants required on newer Supabase projects
-- (RLS policies below still enforce exact row-level permissions)
GRANT USAGE ON SCHEMA public TO anon, authenticated;

GRANT SELECT ON public.categories TO anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.categories TO authenticated;

GRANT SELECT ON public.posts TO anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.posts TO authenticated;

GRANT SELECT ON public.media TO anon;
GRANT SELECT, INSERT, DELETE ON public.media TO authenticated;

-- Categories policies
DROP POLICY IF EXISTS "Public can read categories" ON public.categories;
CREATE POLICY "Public can read categories"
    ON public.categories
    FOR SELECT
    TO anon, authenticated
    USING (true);

DROP POLICY IF EXISTS "Authenticated users can insert categories" ON public.categories;
CREATE POLICY "Authenticated users can insert categories"
    ON public.categories
    FOR INSERT
    TO authenticated
    WITH CHECK (true);

DROP POLICY IF EXISTS "Authenticated users can update categories" ON public.categories;
CREATE POLICY "Authenticated users can update categories"
    ON public.categories
    FOR UPDATE
    TO authenticated
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "Authenticated users can delete categories" ON public.categories;
CREATE POLICY "Authenticated users can delete categories"
    ON public.categories
    FOR DELETE
    TO authenticated
    USING (true);

-- Posts policies
DROP POLICY IF EXISTS "Public can read published posts" ON public.posts;
CREATE POLICY "Public can read published posts"
    ON public.posts
    FOR SELECT
    TO anon
    USING (status = 'published');

DROP POLICY IF EXISTS "Authenticated users can read all posts" ON public.posts;
CREATE POLICY "Authenticated users can read all posts"
    ON public.posts
    FOR SELECT
    TO authenticated
    USING (true);

DROP POLICY IF EXISTS "Authenticated users can insert posts" ON public.posts;
CREATE POLICY "Authenticated users can insert posts"
    ON public.posts
    FOR INSERT
    TO authenticated
    WITH CHECK (true);

DROP POLICY IF EXISTS "Authenticated users can update posts" ON public.posts;
CREATE POLICY "Authenticated users can update posts"
    ON public.posts
    FOR UPDATE
    TO authenticated
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "Authenticated users can delete posts" ON public.posts;
CREATE POLICY "Authenticated users can delete posts"
    ON public.posts
    FOR DELETE
    TO authenticated
    USING (true);

-- Media table policies
DROP POLICY IF EXISTS "Public can read media metadata" ON public.media;
CREATE POLICY "Public can read media metadata"
    ON public.media
    FOR SELECT
    TO anon, authenticated
    USING (true);

DROP POLICY IF EXISTS "Authenticated users can insert media metadata" ON public.media;
CREATE POLICY "Authenticated users can insert media metadata"
    ON public.media
    FOR INSERT
    TO authenticated
    WITH CHECK (true);

DROP POLICY IF EXISTS "Authenticated users can delete media metadata" ON public.media;
CREATE POLICY "Authenticated users can delete media metadata"
    ON public.media
    FOR DELETE
    TO authenticated
    USING (true);

-- ----------------------------------------------------------------------------
-- 7. Supabase Storage Bucket & Policies ("media")
-- ----------------------------------------------------------------------------
-- Create the public "media" bucket if it does not already exist.
INSERT INTO storage.buckets (id, name, public)
VALUES ('media', 'media', true)
ON CONFLICT (id) DO NOTHING;

-- Storage policies for the "media" bucket
DROP POLICY IF EXISTS "Public can view media files" ON storage.objects;
CREATE POLICY "Public can view media files"
    ON storage.objects
    FOR SELECT
    TO anon, authenticated
    USING (bucket_id = 'media');

DROP POLICY IF EXISTS "Authenticated users can upload media files" ON storage.objects;
CREATE POLICY "Authenticated users can upload media files"
    ON storage.objects
    FOR INSERT
    TO authenticated
    WITH CHECK (bucket_id = 'media');

DROP POLICY IF EXISTS "Authenticated users can update media files" ON storage.objects;
CREATE POLICY "Authenticated users can update media files"
    ON storage.objects
    FOR UPDATE
    TO authenticated
    USING (bucket_id = 'media')
    WITH CHECK (bucket_id = 'media');

DROP POLICY IF EXISTS "Authenticated users can delete media files" ON storage.objects;
CREATE POLICY "Authenticated users can delete media files"
    ON storage.objects
    FOR DELETE
    TO authenticated
    USING (bucket_id = 'media');

-- ----------------------------------------------------------------------------
-- 8. Optional Starter Categories (Safe to re-run)
-- ----------------------------------------------------------------------------
INSERT INTO public.categories (name, slug)
VALUES
    ('General', 'general'),
    ('Engineering', 'engineering'),
    ('Product Updates', 'product-updates'),
    ('Tutorials', 'tutorials')
ON CONFLICT (slug) DO NOTHING;
