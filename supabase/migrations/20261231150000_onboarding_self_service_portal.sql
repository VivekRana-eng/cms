-- Optional production migration for direct self-service intern onboarding portal.
-- Allows tokenized lookup and submission securely via SECURITY DEFINER RPCs
-- when SUPABASE_SERVICE_ROLE_KEY is not configured.

ALTER TABLE public.onboarding_candidates
    ADD COLUMN IF NOT EXISTS portal_token TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_onboarding_candidates_portal_token
    ON public.onboarding_candidates (portal_token)
    WHERE portal_token IS NOT NULL AND portal_token <> '';

CREATE OR REPLACE FUNCTION public.get_onboarding_portal(p_token TEXT)
RETURNS SETOF public.onboarding_candidates
LANGUAGE sql
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT *
    FROM public.onboarding_candidates
    WHERE (
        portal_token = p_token
        OR documents_json->>'portal_token' = p_token
    )
    AND p_token IS NOT NULL
    AND length(p_token) >= 12
    LIMIT 1;
$$;

GRANT EXECUTE ON FUNCTION public.get_onboarding_portal(TEXT) TO anon, authenticated, service_role;

CREATE OR REPLACE FUNCTION public.update_onboarding_portal_data(
    p_token TEXT,
    p_documents_json JSONB,
    p_full_name TEXT DEFAULT NULL,
    p_email TEXT DEFAULT NULL,
    p_intern_info TEXT DEFAULT NULL,
    p_status TEXT DEFAULT NULL
)
RETURNS SETOF public.onboarding_candidates
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    RETURN QUERY
    UPDATE public.onboarding_candidates
    SET
        documents_json = COALESCE(p_documents_json, documents_json),
        full_name = COALESCE(NULLIF(trim(p_full_name), ''), full_name),
        email = COALESCE(NULLIF(trim(p_email), ''), email),
        intern_info = COALESCE(p_intern_info, intern_info),
        status = CASE
            WHEN p_status IN ('processing', 'active') THEN p_status
            ELSE status
        END,
        activated_at = CASE
            WHEN p_status = 'active' AND activated_at IS NULL THEN timezone('utc', now())
            ELSE activated_at
        END,
        updated_at = timezone('utc', now())
    WHERE (
        portal_token = p_token
        OR documents_json->>'portal_token' = p_token
    )
    AND p_token IS NOT NULL
    AND length(p_token) >= 12
    RETURNING *;
END;
$$;

GRANT EXECUTE ON FUNCTION public.update_onboarding_portal_data(TEXT, JSONB, TEXT, TEXT, TEXT, TEXT) TO anon, authenticated, service_role;
