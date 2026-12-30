-- ============================================================================
-- F13 CMS — Employee Onboarding Candidates Table
-- ============================================================================
-- Workflow:
--   1. HR enters candidate name + email (+ optional document to sign).
--   2. Candidate is added with status = 'processing'.
--   3. Once HR uploads the signed document, status automatically becomes 'active'.
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS public.onboarding_candidates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending_admin' CHECK (status IN ('pending_admin', 'rejected', 'processing', 'active')),
    doc_notes TEXT NOT NULL DEFAULT '',
    documents_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    sent_doc_name TEXT NOT NULL DEFAULT '',
    sent_doc_url TEXT NOT NULL DEFAULT '',
    signed_doc_name TEXT NOT NULL DEFAULT '',
    signed_doc_url TEXT NOT NULL DEFAULT '',
    intern_info TEXT NOT NULL DEFAULT '',
    admin_feedback TEXT NOT NULL DEFAULT '',
    reviewed_by TEXT NOT NULL DEFAULT '',
    reviewed_at TIMESTAMPTZ,
    email_sent BOOLEAN NOT NULL DEFAULT false,
    added_by TEXT NOT NULL DEFAULT '',
    activated_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

-- Upgrade existing table safely (idempotent)
ALTER TABLE public.onboarding_candidates
    ADD COLUMN IF NOT EXISTS doc_notes TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS documents_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS intern_info TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS admin_feedback TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS reviewed_by TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'onboarding_candidates_status_check') THEN
        ALTER TABLE public.onboarding_candidates DROP CONSTRAINT onboarding_candidates_status_check;
    END IF;
    ALTER TABLE public.onboarding_candidates
        ADD CONSTRAINT onboarding_candidates_status_check
        CHECK (status IN ('pending_admin', 'rejected', 'processing', 'active'));
END $$;

CREATE INDEX IF NOT EXISTS idx_onboarding_candidates_status
    ON public.onboarding_candidates (status, created_at DESC);

ALTER TABLE public.onboarding_candidates ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Authenticated users can manage onboarding" ON public.onboarding_candidates;
CREATE POLICY "Authenticated users can manage onboarding"
    ON public.onboarding_candidates
    FOR ALL
    TO authenticated
    USING (true)
    WITH CHECK (true);

GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.onboarding_candidates TO authenticated, service_role;
