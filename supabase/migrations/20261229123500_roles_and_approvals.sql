-- ============================================================================
-- PulseCMS Role-Based Access Control (Admin / HR / Staff) & Approval Workflow
-- ============================================================================
-- Roles:
--   - admin  : Full access (publish, approve drafts, delete, categories, staff)
--   - hr     : Can add/manage staff accounts, generate credentials & set permissions
--   - editor : Staff/Editor — granular permissions stored in `permissions` JSONB
--              (defaults to draft-only: add + edit drafts + upload media;
--              CANNOT publish, delete, manage categories, or manage staff).
--
-- Automatically sets:
--   - testing@example.com -> 'editor' (draft-only)
--   - all other existing auth.users -> 'admin'
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ----------------------------------------------------------------------------
-- 1. user_roles table (with granular permissions JSONB)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.user_roles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID REFERENCES auth.users(id) ON DELETE SET NULL,
    email TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'editor',
    permissions JSONB NOT NULL DEFAULT '{
        "can_add": true,
        "can_edit": true,
        "can_delete": false,
        "can_publish": false,
        "can_upload_media": true,
        "can_manage_categories": false,
        "can_manage_staff": false
    }'::jsonb,
    added_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

ALTER TABLE public.user_roles
    ADD COLUMN IF NOT EXISTS permissions JSONB NOT NULL DEFAULT '{
        "can_add": true,
        "can_edit": true,
        "can_delete": false,
        "can_publish": false,
        "can_upload_media": true,
        "can_manage_categories": false,
        "can_manage_staff": false
    }'::jsonb;

-- Allow 'admin', 'hr', 'editor' roles
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'user_roles_role_check') THEN
        ALTER TABLE public.user_roles DROP CONSTRAINT user_roles_role_check;
    END IF;
    ALTER TABLE public.user_roles
        ADD CONSTRAINT user_roles_role_check
        CHECK (role IN ('admin', 'hr', 'editor'));
END $$;

CREATE INDEX IF NOT EXISTS idx_user_roles_email ON public.user_roles (lower(email));
CREATE INDEX IF NOT EXISTS idx_user_roles_role ON public.user_roles (role);

-- Track which user submitted each draft
ALTER TABLE public.posts
    ADD COLUMN IF NOT EXISTS submitted_by TEXT NOT NULL DEFAULT '';
ALTER TABLE public.pages
    ADD COLUMN IF NOT EXISTS submitted_by TEXT NOT NULL DEFAULT '';
ALTER TABLE public.content_blocks
    ADD COLUMN IF NOT EXISTS submitted_by TEXT NOT NULL DEFAULT '';

-- ----------------------------------------------------------------------------
-- 2. Seed existing Auth users safely
-- ----------------------------------------------------------------------------
INSERT INTO public.user_roles (user_id, email, full_name, role, permissions, added_by)
SELECT
    u.id,
    lower(u.email),
    split_part(u.email, '@', 1),
    CASE
        WHEN lower(u.email) = 'testing@example.com' THEN 'editor'
        ELSE 'admin'
    END,
    CASE
        WHEN lower(u.email) = 'testing@example.com' THEN '{
            "can_add": true,
            "can_edit": true,
            "can_delete": false,
            "can_publish": false,
            "can_upload_media": true,
            "can_manage_categories": false,
            "can_manage_staff": false
        }'::jsonb
        ELSE '{
            "can_add": true,
            "can_edit": true,
            "can_delete": true,
            "can_publish": true,
            "can_upload_media": true,
            "can_manage_categories": true,
            "can_manage_staff": true
        }'::jsonb
    END,
    'migration'
FROM auth.users u
WHERE u.email IS NOT NULL
ON CONFLICT (email) DO NOTHING;

UPDATE public.user_roles
SET role = 'editor',
    permissions = '{
        "can_add": true,
        "can_edit": true,
        "can_delete": false,
        "can_publish": false,
        "can_upload_media": true,
        "can_manage_categories": false,
        "can_manage_staff": false
    }'::jsonb
WHERE lower(email) = 'testing@example.com';

-- ----------------------------------------------------------------------------
-- 3. Security-definer helper functions for RLS policies
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.is_admin()
RETURNS BOOLEAN
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.user_roles ur
        WHERE lower(ur.email) = lower(COALESCE(auth.jwt() ->> 'email', ''))
          AND ur.role = 'admin'
    );
$$;

CREATE OR REPLACE FUNCTION public.has_permission(perm_key TEXT)
RETURNS BOOLEAN
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.user_roles ur
        WHERE lower(ur.email) = lower(COALESCE(auth.jwt() ->> 'email', ''))
          AND (
              ur.role = 'admin'
              OR COALESCE((ur.permissions ->> perm_key)::boolean, false) = true
              OR (perm_key = 'can_manage_staff' AND ur.role = 'hr')
          )
    );
$$;

GRANT EXECUTE ON FUNCTION public.is_admin() TO anon, authenticated;
GRANT EXECUTE ON FUNCTION public.has_permission(TEXT) TO anon, authenticated;

-- ----------------------------------------------------------------------------
-- 4. Grants & RLS Policies for user_roles
-- ----------------------------------------------------------------------------
ALTER TABLE public.user_roles ENABLE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.user_roles TO authenticated;

DROP POLICY IF EXISTS "Users read own role or admins read all" ON public.user_roles;
CREATE POLICY "Users read own role or admins read all"
    ON public.user_roles FOR SELECT TO authenticated
    USING (
        public.has_permission('can_manage_staff')
        OR lower(email) = lower(COALESCE(auth.jwt() ->> 'email', ''))
    );

DROP POLICY IF EXISTS "Admins can insert user roles" ON public.user_roles;
CREATE POLICY "Admins can insert user roles"
    ON public.user_roles FOR INSERT TO authenticated
    WITH CHECK (public.has_permission('can_manage_staff'));

DROP POLICY IF EXISTS "Admins can update user roles" ON public.user_roles;
CREATE POLICY "Admins can update user roles"
    ON public.user_roles FOR UPDATE TO authenticated
    USING (public.has_permission('can_manage_staff'))
    WITH CHECK (public.has_permission('can_manage_staff'));

DROP POLICY IF EXISTS "Admins can delete user roles" ON public.user_roles;
CREATE POLICY "Admins can delete user roles"
    ON public.user_roles FOR DELETE TO authenticated
    USING (public.has_permission('can_manage_staff'));

-- ----------------------------------------------------------------------------
-- 5. Granular RLS on posts, pages, content_blocks, categories & media
-- ----------------------------------------------------------------------------
-- POSTS
DROP POLICY IF EXISTS "Authenticated users can insert posts" ON public.posts;
CREATE POLICY "Authenticated users can insert posts"
    ON public.posts FOR INSERT TO authenticated
    WITH CHECK (public.has_permission('can_add') AND (public.has_permission('can_publish') OR status = 'draft'));

DROP POLICY IF EXISTS "Authenticated users can update posts" ON public.posts;
CREATE POLICY "Authenticated users can update posts"
    ON public.posts FOR UPDATE TO authenticated
    USING (public.has_permission('can_edit') AND (public.has_permission('can_publish') OR status = 'draft'))
    WITH CHECK (public.has_permission('can_edit') AND (public.has_permission('can_publish') OR status = 'draft'));

DROP POLICY IF EXISTS "Authenticated users can delete posts" ON public.posts;
CREATE POLICY "Authenticated users can delete posts"
    ON public.posts FOR DELETE TO authenticated
    USING (public.has_permission('can_delete'));

-- PAGES
DROP POLICY IF EXISTS "Authenticated users can insert pages" ON public.pages;
CREATE POLICY "Authenticated users can insert pages"
    ON public.pages FOR INSERT TO authenticated
    WITH CHECK (public.has_permission('can_add') AND (public.has_permission('can_publish') OR status = 'draft'));

DROP POLICY IF EXISTS "Authenticated users can update pages" ON public.pages;
CREATE POLICY "Authenticated users can update pages"
    ON public.pages FOR UPDATE TO authenticated
    USING (public.has_permission('can_edit') AND (public.has_permission('can_publish') OR status = 'draft'))
    WITH CHECK (public.has_permission('can_edit') AND (public.has_permission('can_publish') OR status = 'draft'));

DROP POLICY IF EXISTS "Authenticated users can delete pages" ON public.pages;
CREATE POLICY "Authenticated users can delete pages"
    ON public.pages FOR DELETE TO authenticated
    USING (public.has_permission('can_delete'));

-- CONTENT BLOCKS
DROP POLICY IF EXISTS "Authenticated users can insert blocks" ON public.content_blocks;
CREATE POLICY "Authenticated users can insert blocks"
    ON public.content_blocks FOR INSERT TO authenticated
    WITH CHECK (public.has_permission('can_add') AND (public.has_permission('can_publish') OR status = 'draft'));

DROP POLICY IF EXISTS "Authenticated users can update blocks" ON public.content_blocks;
CREATE POLICY "Authenticated users can update blocks"
    ON public.content_blocks FOR UPDATE TO authenticated
    USING (public.has_permission('can_edit') AND (public.has_permission('can_publish') OR status = 'draft'))
    WITH CHECK (public.has_permission('can_edit') AND (public.has_permission('can_publish') OR status = 'draft'));

DROP POLICY IF EXISTS "Authenticated users can delete blocks" ON public.content_blocks;
CREATE POLICY "Authenticated users can delete blocks"
    ON public.content_blocks FOR DELETE TO authenticated
    USING (public.has_permission('can_delete'));

-- CATEGORIES
DROP POLICY IF EXISTS "Authenticated users can insert categories" ON public.categories;
CREATE POLICY "Authenticated users can insert categories"
    ON public.categories FOR INSERT TO authenticated
    WITH CHECK (public.has_permission('can_manage_categories'));

DROP POLICY IF EXISTS "Authenticated users can update categories" ON public.categories;
CREATE POLICY "Authenticated users can update categories"
    ON public.categories FOR UPDATE TO authenticated
    USING (public.has_permission('can_manage_categories'))
    WITH CHECK (public.has_permission('can_manage_categories'));

DROP POLICY IF EXISTS "Authenticated users can delete categories" ON public.categories;
CREATE POLICY "Authenticated users can delete categories"
    ON public.categories FOR DELETE TO authenticated
    USING (public.has_permission('can_manage_categories'));

-- MEDIA
DROP POLICY IF EXISTS "Authenticated users can insert media metadata" ON public.media;
CREATE POLICY "Authenticated users can insert media metadata"
    ON public.media FOR INSERT TO authenticated
    WITH CHECK (public.has_permission('can_upload_media'));

DROP POLICY IF EXISTS "Authenticated users can delete media metadata" ON public.media;
CREATE POLICY "Authenticated users can delete media metadata"
    ON public.media FOR DELETE TO authenticated
    USING (public.has_permission('can_delete'));

DROP POLICY IF EXISTS "Authenticated users can delete media files" ON storage.objects;
CREATE POLICY "Authenticated users can delete media files"
    ON storage.objects FOR DELETE TO authenticated
    USING (bucket_id = 'media' AND public.has_permission('can_delete'));

NOTIFY pgrst, 'reload schema';

SELECT email, role, permissions, created_at
FROM public.user_roles
ORDER BY role ASC, email ASC;
