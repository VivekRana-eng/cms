-- F13 CMS offboarding workflow, clearance tracking, certificates and email audit.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

ALTER TABLE public.onboarding_candidates
    DROP CONSTRAINT IF EXISTS onboarding_candidates_status_check;
ALTER TABLE public.onboarding_candidates
    ADD CONSTRAINT onboarding_candidates_status_check
    CHECK (status IN ('pending_admin', 'rejected', 'processing', 'active', 'former'));

CREATE TABLE IF NOT EXISTS public.offboarding_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id UUID NOT NULL REFERENCES public.onboarding_candidates(id) ON DELETE RESTRICT,
    intern_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    last_working_day DATE,
    reason TEXT NOT NULL DEFAULT '',
    exit_remarks TEXT NOT NULL DEFAULT '',
    additional_comments TEXT NOT NULL DEFAULT '',
    handover_info TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'pending_admin', 'needs_hr_revision', 'clearance_in_progress', 'final_verification', 'certificate_awaiting_review', 'certificate_correction_requested', 'certificate_approved', 'certificate_sent', 'completed')),
    requested_by TEXT NOT NULL DEFAULT '',
    submitted_at TIMESTAMPTZ,
    admin_feedback TEXT NOT NULL DEFAULT '',
    approved_by TEXT NOT NULL DEFAULT '',
    approved_at TIMESTAMPTZ,
    final_verified_by TEXT NOT NULL DEFAULT '',
    final_verified_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (candidate_id)
);
CREATE INDEX IF NOT EXISTS idx_offboarding_requests_status_created
    ON public.offboarding_requests (status, created_at DESC);

CREATE TABLE IF NOT EXISTS public.offboarding_checklists (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id UUID NOT NULL REFERENCES public.offboarding_requests(id) ON DELETE CASCADE,
    department TEXT NOT NULL,
    task_key TEXT NOT NULL,
    task_label TEXT NOT NULL,
    assigned_to TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'in_progress', 'complete')),
    comments TEXT NOT NULL DEFAULT '',
    completed_by TEXT NOT NULL DEFAULT '',
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (request_id, task_key)
);
CREATE INDEX IF NOT EXISTS idx_offboarding_checklists_request
    ON public.offboarding_checklists (request_id, department, created_at);

CREATE TABLE IF NOT EXISTS public.offboarding_clearances (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id UUID NOT NULL REFERENCES public.offboarding_requests(id) ON DELETE CASCADE,
    department TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'in_progress', 'complete')),
    assigned_to TEXT NOT NULL DEFAULT '',
    comments TEXT NOT NULL DEFAULT '',
    cleared_by TEXT NOT NULL DEFAULT '',
    completed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (request_id, department)
);

CREATE TABLE IF NOT EXISTS public.offboarding_approvals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id UUID NOT NULL REFERENCES public.offboarding_requests(id) ON DELETE CASCADE,
    action TEXT NOT NULL CHECK (action IN ('submitted', 'resubmitted', 'approved', 'rejected', 'final_verified')),
    actor_email TEXT NOT NULL DEFAULT '',
    comments TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);
CREATE INDEX IF NOT EXISTS idx_offboarding_approvals_request
    ON public.offboarding_approvals (request_id, created_at DESC);

CREATE TABLE IF NOT EXISTS public.exit_interviews (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id UUID NOT NULL UNIQUE REFERENCES public.offboarding_requests(id) ON DELETE CASCADE,
    scheduled_at TIMESTAMPTZ,
    interviewer TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'not_scheduled' CHECK (status IN ('not_scheduled', 'scheduled', 'complete', 'not_applicable')),
    notes TEXT NOT NULL DEFAULT '',
    completed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

CREATE TABLE IF NOT EXISTS public.generated_certificates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id UUID NOT NULL UNIQUE REFERENCES public.offboarding_requests(id) ON DELETE RESTRICT,
    reference_id TEXT NOT NULL UNIQUE,
    current_version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'awaiting_hr_review'
        CHECK (status IN ('awaiting_hr_review', 'correction_requested', 'approved', 'sent')),
    reviewed_by TEXT NOT NULL DEFAULT '',
    reviewed_at TIMESTAMPTZ,
    review_comments TEXT NOT NULL DEFAULT '',
    delivery_status TEXT NOT NULL DEFAULT 'not_sent'
        CHECK (delivery_status IN ('not_sent', 'sending', 'failed', 'sent')),
    sent_at TIMESTAMPTZ,
    last_email_error TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

CREATE TABLE IF NOT EXISTS public.certificate_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    certificate_id UUID NOT NULL REFERENCES public.generated_certificates(id) ON DELETE RESTRICT,
    version_number INTEGER NOT NULL,
    storage_path TEXT NOT NULL,
    data_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    generated_by TEXT NOT NULL DEFAULT '',
    correction_note TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (certificate_id, version_number)
);

CREATE TABLE IF NOT EXISTS public.offboarding_email_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id UUID NOT NULL REFERENCES public.offboarding_requests(id) ON DELETE RESTRICT,
    certificate_id UUID NOT NULL REFERENCES public.generated_certificates(id) ON DELETE RESTRICT,
    version_id UUID NOT NULL REFERENCES public.certificate_versions(id) ON DELETE RESTRICT,
    to_email TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('sending', 'sent', 'failed')),
    error_message TEXT NOT NULL DEFAULT '',
    actor_email TEXT NOT NULL DEFAULT '',
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    sent_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_offboarding_email_logs_request
    ON public.offboarding_email_logs (request_id, attempted_at DESC);

CREATE TABLE IF NOT EXISTS public.offboarding_audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id UUID NOT NULL REFERENCES public.offboarding_requests(id) ON DELETE RESTRICT,
    actor_email TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);
CREATE INDEX IF NOT EXISTS idx_offboarding_audit_request
    ON public.offboarding_audit_logs (request_id, created_at DESC);

ALTER TABLE public.offboarding_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.offboarding_checklists ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.offboarding_clearances ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.offboarding_approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exit_interviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.generated_certificates ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.certificate_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.offboarding_email_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.offboarding_audit_logs ENABLE ROW LEVEL SECURITY;

DO $$
DECLARE table_name TEXT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'offboarding_requests', 'offboarding_checklists', 'offboarding_clearances',
        'exit_interviews', 'generated_certificates'
    ] LOOP
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', table_name || '_hr_admin_read', table_name);
        EXECUTE format('CREATE POLICY %I ON public.%I FOR SELECT TO authenticated USING (public.has_permission(''can_manage_staff''))', table_name || '_hr_admin_read', table_name);
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', table_name || '_hr_admin_insert', table_name);
        EXECUTE format('CREATE POLICY %I ON public.%I FOR INSERT TO authenticated WITH CHECK (public.has_permission(''can_manage_staff''))', table_name || '_hr_admin_insert', table_name);
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', table_name || '_hr_admin_update', table_name);
        EXECUTE format('CREATE POLICY %I ON public.%I FOR UPDATE TO authenticated USING (public.has_permission(''can_manage_staff'')) WITH CHECK (public.has_permission(''can_manage_staff''))', table_name || '_hr_admin_update', table_name);
    END LOOP;
END $$;

-- History tables are append-only for HR/Admin users.
DO $$
DECLARE table_name TEXT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'offboarding_approvals', 'certificate_versions', 'offboarding_email_logs', 'offboarding_audit_logs'
    ] LOOP
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', table_name || '_hr_admin_read', table_name);
        EXECUTE format('CREATE POLICY %I ON public.%I FOR SELECT TO authenticated USING (public.has_permission(''can_manage_staff''))', table_name || '_hr_admin_read', table_name);
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', table_name || '_hr_admin_insert', table_name);
        EXECUTE format('CREATE POLICY %I ON public.%I FOR INSERT TO authenticated WITH CHECK (public.has_permission(''can_manage_staff''))', table_name || '_hr_admin_insert', table_name);
    END LOOP;
END $$;

DROP POLICY IF EXISTS offboarding_requests_hr_admin_insert ON public.offboarding_requests;
CREATE POLICY offboarding_requests_hr_admin_insert
    ON public.offboarding_requests FOR INSERT TO authenticated
    WITH CHECK (public.has_permission('can_manage_staff') AND status IN ('draft', 'pending_admin'));
DROP POLICY IF EXISTS offboarding_requests_hr_admin_update ON public.offboarding_requests;
CREATE POLICY offboarding_requests_hr_admin_update
    ON public.offboarding_requests FOR UPDATE TO authenticated
    USING (public.has_permission('can_manage_staff'))
    WITH CHECK (
        public.has_permission('can_manage_staff')
        AND (public.is_admin() OR status IN (
            'draft', 'pending_admin', 'needs_hr_revision', 'final_verification',
            'certificate_awaiting_review', 'certificate_correction_requested',
            'certificate_approved', 'certificate_sent'
        ))
    );

DROP POLICY IF EXISTS offboarding_approvals_hr_admin_insert ON public.offboarding_approvals;
CREATE POLICY offboarding_approvals_hr_admin_insert
    ON public.offboarding_approvals FOR INSERT TO authenticated
    WITH CHECK (
        public.has_permission('can_manage_staff')
        AND (public.is_admin() OR action IN ('submitted', 'resubmitted'))
    );

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
    public.offboarding_requests, public.offboarding_checklists, public.offboarding_clearances,
    public.offboarding_approvals, public.exit_interviews, public.generated_certificates,
    public.certificate_versions, public.offboarding_email_logs, public.offboarding_audit_logs
TO authenticated, service_role;

INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES ('offboarding-certificates', 'offboarding-certificates', false, 10485760, ARRAY['application/pdf'])
ON CONFLICT (id) DO UPDATE SET public = false, file_size_limit = 10485760, allowed_mime_types = ARRAY['application/pdf'];

DROP POLICY IF EXISTS "HR and Admin manage offboarding certificates" ON storage.objects;
CREATE POLICY "HR and Admin manage offboarding certificates"
    ON storage.objects FOR ALL TO authenticated
    USING (bucket_id = 'offboarding-certificates' AND public.has_permission('can_manage_staff'))
    WITH CHECK (bucket_id = 'offboarding-certificates' AND public.has_permission('can_manage_staff'));

CREATE OR REPLACE FUNCTION public.complete_offboarding_request(p_request_id UUID, p_completed_by TEXT)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE candidate_uuid UUID;
BEGIN
    IF NOT public.has_permission('can_manage_staff') THEN
        RAISE EXCEPTION 'HR or Admin permission required';
    END IF;

    SELECT candidate_id INTO candidate_uuid
    FROM public.offboarding_requests
    WHERE id = p_request_id AND status = 'certificate_sent'
    FOR UPDATE;
    IF candidate_uuid IS NULL THEN
        RAISE EXCEPTION 'Certificate must be sent before offboarding can be completed';
    END IF;
    IF EXISTS (
        SELECT 1 FROM public.offboarding_checklists
        WHERE request_id = p_request_id AND status <> 'complete'
    ) THEN
        RAISE EXCEPTION 'All clearance checklist items must be complete';
    END IF;

    UPDATE public.onboarding_candidates SET status = 'former', updated_at = timezone('utc', now())
    WHERE id = candidate_uuid AND status = 'active';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Active intern record was not found';
    END IF;

    UPDATE public.offboarding_requests
    SET status = 'completed', completed_at = timezone('utc', now()), updated_at = timezone('utc', now())
    WHERE id = p_request_id;
    INSERT INTO public.offboarding_audit_logs (request_id, actor_email, action, details)
    VALUES (p_request_id, p_completed_by, 'offboarding_completed', jsonb_build_object('intern_status', 'former'));
    RETURN TRUE;
END;
$$;
GRANT EXECUTE ON FUNCTION public.complete_offboarding_request(UUID, TEXT) TO authenticated, service_role;

CREATE OR REPLACE FUNCTION public.record_offboarding_certificate_sent(
    p_request_id UUID, p_certificate_id UUID, p_sent_at TIMESTAMPTZ
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    IF NOT public.has_permission('can_manage_staff') THEN
        RAISE EXCEPTION 'HR or Admin permission required';
    END IF;
    UPDATE public.generated_certificates
    SET status = 'sent', delivery_status = 'sent', sent_at = p_sent_at,
        last_email_error = '', updated_at = timezone('utc', now())
    WHERE id = p_certificate_id AND request_id = p_request_id
      AND status = 'approved' AND delivery_status = 'sending';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Certificate is not in a sendable state';
    END IF;
    UPDATE public.offboarding_requests
    SET status = 'certificate_sent', updated_at = timezone('utc', now())
    WHERE id = p_request_id;
    INSERT INTO public.offboarding_audit_logs (request_id, actor_email, action, details)
    SELECT p_request_id, COALESCE(auth.jwt() ->> 'email', ''), 'certificate_sent',
           jsonb_build_object('certificate_id', p_certificate_id, 'sent_at', p_sent_at)
    WHERE NOT EXISTS (
        SELECT 1 FROM public.offboarding_audit_logs
        WHERE request_id = p_request_id AND action = 'certificate_sent'
          AND details ->> 'certificate_id' = p_certificate_id::text
    );
    RETURN TRUE;
END;
$$;
GRANT EXECUTE ON FUNCTION public.record_offboarding_certificate_sent(UUID, UUID, TIMESTAMPTZ) TO authenticated, service_role;
