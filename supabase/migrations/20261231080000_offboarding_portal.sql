-- ============================================================================
-- F13CMS — Complete Employee / Intern Offboarding Portal Migration
-- ============================================================================
-- Safely extends `onboarding_candidates` and creates the 9 offboarding tables
-- plus `offboarding_notifications`, RLS policies, indexes, triggers, and a
-- column-restricted public certificate verification RPC (`verify_certificate`).
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ----------------------------------------------------------------------------
-- 1. Helper: is_hr_or_admin() (SECURITY DEFINER, safe search_path)
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.is_hr_or_admin()
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.user_roles ur
        WHERE lower(ur.email) = lower(coalesce(auth.jwt() ->> 'email', ''))
          AND (
              ur.role IN ('admin', 'hr')
              OR coalesce((ur.permissions ->> 'can_manage_staff')::boolean, false) = true
          )
    );
$$;

REVOKE EXECUTE ON FUNCTION public.is_hr_or_admin() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.is_hr_or_admin() TO authenticated;

-- ----------------------------------------------------------------------------
-- 2. Safely extend existing `onboarding_candidates` for Former Intern status
-- ----------------------------------------------------------------------------
ALTER TABLE public.onboarding_candidates
    ADD COLUMN IF NOT EXISTS employee_code TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS department TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS reporting_manager TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS joining_date DATE,
    ADD COLUMN IF NOT EXISTS duration_text TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS pronoun TEXT NOT NULL DEFAULT 'they',
    ADD COLUMN IF NOT EXISTS offboarded_at TIMESTAMPTZ;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'onboarding_candidates_status_check') THEN
        ALTER TABLE public.onboarding_candidates DROP CONSTRAINT onboarding_candidates_status_check;
    END IF;
    ALTER TABLE public.onboarding_candidates
        ADD CONSTRAINT onboarding_candidates_status_check
        CHECK (status IN ('pending_admin', 'rejected', 'processing', 'active', 'former_intern'));
END $$;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'onboarding_candidates_pronoun_check') THEN
        ALTER TABLE public.onboarding_candidates DROP CONSTRAINT onboarding_candidates_pronoun_check;
    END IF;
    ALTER TABLE public.onboarding_candidates
        ADD CONSTRAINT onboarding_candidates_pronoun_check
        CHECK (pronoun IN ('he', 'she', 'they'));
END $$;

-- ----------------------------------------------------------------------------
-- 3. offboarding_requests
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.offboarding_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id UUID REFERENCES public.onboarding_candidates(id) ON DELETE SET NULL,
    employee_code TEXT NOT NULL DEFAULT '',
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    position TEXT NOT NULL DEFAULT '',
    department TEXT NOT NULL DEFAULT '',
    reporting_manager TEXT NOT NULL DEFAULT '',
    joining_date DATE,
    duration_text TEXT NOT NULL DEFAULT '',
    pronoun TEXT NOT NULL DEFAULT 'they' CHECK (pronoun IN ('he', 'she', 'they')),
    last_working_day DATE,
    reason TEXT NOT NULL DEFAULT '',
    exit_remarks TEXT NOT NULL DEFAULT '',
    additional_comments TEXT NOT NULL DEFAULT '',
    handover_info TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN (
        'draft',
        'submitted',
        'pending_admin',
        'requires_revision',
        'approved',
        'clearance_in_progress',
        'dept_clearance_pending',
        'hr_clearance_pending',
        'it_clearance_pending',
        'finance_clearance_pending',
        'final_verification',
        'certificate_generation',
        'certificate_review',
        'certificate_approved',
        'certificate_sent',
        'completed'
    )),
    admin_feedback TEXT NOT NULL DEFAULT '',
    submitted_by TEXT NOT NULL DEFAULT '',
    submitted_at TIMESTAMPTZ,
    reviewed_by TEXT NOT NULL DEFAULT '',
    reviewed_at TIMESTAMPTZ,
    completed_by TEXT NOT NULL DEFAULT '',
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_offboarding_requests_candidate_id
    ON public.offboarding_requests (candidate_id);
CREATE INDEX IF NOT EXISTS idx_offboarding_requests_status
    ON public.offboarding_requests (status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_offboarding_requests_email
    ON public.offboarding_requests (lower(email));

-- ----------------------------------------------------------------------------
-- 4. offboarding_checklists
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.offboarding_checklists (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    offboarding_id UUID NOT NULL REFERENCES public.offboarding_requests(id) ON DELETE CASCADE,
    department TEXT NOT NULL CHECK (department IN ('hr', 'manager', 'it', 'finance', 'final')),
    task_key TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    is_mandatory BOOLEAN NOT NULL DEFAULT true,
    assigned_to TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'in_progress', 'completed', 'na')),
    comments TEXT NOT NULL DEFAULT '',
    sort_order INT NOT NULL DEFAULT 0,
    completed_by TEXT NOT NULL DEFAULT '',
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (offboarding_id, task_key)
);

CREATE INDEX IF NOT EXISTS idx_offboarding_checklists_offboarding_id
    ON public.offboarding_checklists (offboarding_id, department, sort_order);

-- ----------------------------------------------------------------------------
-- 5. offboarding_clearances (department-level summary rollup)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.offboarding_clearances (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    offboarding_id UUID NOT NULL REFERENCES public.offboarding_requests(id) ON DELETE CASCADE,
    department TEXT NOT NULL CHECK (department IN ('hr', 'manager', 'it', 'finance', 'final')),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'in_progress', 'cleared', 'rejected')),
    comments TEXT NOT NULL DEFAULT '',
    verified_by TEXT NOT NULL DEFAULT '',
    verified_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (offboarding_id, department)
);

CREATE INDEX IF NOT EXISTS idx_offboarding_clearances_offboarding_id
    ON public.offboarding_clearances (offboarding_id);

-- ----------------------------------------------------------------------------
-- 6. offboarding_approvals (immutable history)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.offboarding_approvals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    offboarding_id UUID NOT NULL REFERENCES public.offboarding_requests(id) ON DELETE CASCADE,
    action TEXT NOT NULL CHECK (action IN ('submitted', 'approved', 'rejected', 'resubmitted', 'final_verified', 'completed')),
    actor_email TEXT NOT NULL DEFAULT '',
    actor_role TEXT NOT NULL DEFAULT '',
    feedback TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_offboarding_approvals_offboarding_id
    ON public.offboarding_approvals (offboarding_id, created_at DESC);

-- ----------------------------------------------------------------------------
-- 7. exit_interviews
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.exit_interviews (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    offboarding_id UUID NOT NULL UNIQUE REFERENCES public.offboarding_requests(id) ON DELETE CASCADE,
    conducted_by TEXT NOT NULL DEFAULT '',
    interview_date DATE,
    feedback_summary TEXT NOT NULL DEFAULT '',
    strengths TEXT NOT NULL DEFAULT '',
    improvements TEXT NOT NULL DEFAULT '',
    rehire_eligible BOOLEAN,
    notes TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

-- ----------------------------------------------------------------------------
-- 8. generated_certificates
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.generated_certificates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    offboarding_id UUID NOT NULL UNIQUE REFERENCES public.offboarding_requests(id) ON DELETE CASCADE,
    cert_no TEXT NOT NULL UNIQUE,
    intern_name TEXT NOT NULL,
    position TEXT NOT NULL DEFAULT '',
    department TEXT NOT NULL DEFAULT '',
    start_date DATE,
    end_date DATE,
    duration_text TEXT NOT NULL DEFAULT '',
    issue_date DATE NOT NULL DEFAULT CURRENT_DATE,
    pronoun TEXT NOT NULL DEFAULT 'they' CHECK (pronoun IN ('he', 'she', 'they')),
    body_paragraph_1 TEXT NOT NULL DEFAULT '',
    body_paragraph_2 TEXT NOT NULL DEFAULT '',
    signatory_name TEXT NOT NULL DEFAULT 'Kartik Kharbanda',
    signatory_title TEXT NOT NULL DEFAULT 'Co-founder & Director',
    location TEXT NOT NULL DEFAULT 'New Delhi - IN',
    validation_url TEXT NOT NULL DEFAULT '',
    pdf_storage_path TEXT NOT NULL DEFAULT '',
    pdf_url TEXT NOT NULL DEFAULT '',
    storage_status TEXT NOT NULL DEFAULT 'local' CHECK (storage_status IN ('supabase', 'local', 'failed')),
    version_number INT NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'awaiting_hr_review' CHECK (status IN (
        'draft',
        'awaiting_hr_review',
        'changes_requested',
        'approved',
        'sent',
        'revoked'
    )),
    hr_reviewed_by TEXT NOT NULL DEFAULT '',
    hr_reviewed_at TIMESTAMPTZ,
    hr_review_notes TEXT NOT NULL DEFAULT '',
    sent_at TIMESTAMPTZ,
    sent_to_email TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_generated_certificates_cert_no
    ON public.generated_certificates (cert_no);
CREATE INDEX IF NOT EXISTS idx_generated_certificates_status
    ON public.generated_certificates (status, updated_at DESC);

-- ----------------------------------------------------------------------------
-- 9. certificate_versions (full version history)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.certificate_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    certificate_id UUID NOT NULL REFERENCES public.generated_certificates(id) ON DELETE CASCADE,
    offboarding_id UUID NOT NULL REFERENCES public.offboarding_requests(id) ON DELETE CASCADE,
    version_number INT NOT NULL,
    snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    pdf_storage_path TEXT NOT NULL DEFAULT '',
    pdf_url TEXT NOT NULL DEFAULT '',
    change_reason TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (certificate_id, version_number)
);

CREATE INDEX IF NOT EXISTS idx_certificate_versions_certificate_id
    ON public.certificate_versions (certificate_id, version_number DESC);
CREATE INDEX IF NOT EXISTS idx_certificate_versions_offboarding_id
    ON public.certificate_versions (offboarding_id);

-- ----------------------------------------------------------------------------
-- 10. offboarding_email_logs
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.offboarding_email_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    offboarding_id UUID NOT NULL REFERENCES public.offboarding_requests(id) ON DELETE CASCADE,
    certificate_id UUID REFERENCES public.generated_certificates(id) ON DELETE SET NULL,
    recipient_email TEXT NOT NULL,
    subject TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'sent', 'failed', 'smtp_not_configured')),
    error_message TEXT NOT NULL DEFAULT '',
    attempt_number INT NOT NULL DEFAULT 1,
    idempotency_key TEXT UNIQUE,
    sent_by TEXT NOT NULL DEFAULT '',
    sent_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_offboarding_email_logs_offboarding_id
    ON public.offboarding_email_logs (offboarding_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_offboarding_email_logs_certificate_id
    ON public.offboarding_email_logs (certificate_id);

-- ----------------------------------------------------------------------------
-- 11. offboarding_audit_logs
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.offboarding_audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    offboarding_id UUID REFERENCES public.offboarding_requests(id) ON DELETE CASCADE,
    actor_email TEXT NOT NULL DEFAULT '',
    actor_role TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    from_status TEXT NOT NULL DEFAULT '',
    to_status TEXT NOT NULL DEFAULT '',
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_offboarding_audit_logs_offboarding_id
    ON public.offboarding_audit_logs (offboarding_id, created_at DESC);

-- ----------------------------------------------------------------------------
-- 12. offboarding_notifications
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.offboarding_notifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    offboarding_id UUID REFERENCES public.offboarding_requests(id) ON DELETE CASCADE,
    target_role TEXT NOT NULL CHECK (target_role IN ('admin', 'hr', 'both')),
    title TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'info' CHECK (category IN ('info', 'success', 'warning', 'error')),
    is_read BOOLEAN NOT NULL DEFAULT false,
    read_by TEXT NOT NULL DEFAULT '',
    read_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_offboarding_notifications_unread
    ON public.offboarding_notifications (target_role, is_read, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_offboarding_notifications_offboarding_id
    ON public.offboarding_notifications (offboarding_id);

-- ----------------------------------------------------------------------------
-- 13. Updated-at triggers (reuse hardened public.handle_updated_at())
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS set_offboarding_requests_updated_at ON public.offboarding_requests;
CREATE TRIGGER set_offboarding_requests_updated_at
    BEFORE UPDATE ON public.offboarding_requests
    FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at();

DROP TRIGGER IF EXISTS set_offboarding_checklists_updated_at ON public.offboarding_checklists;
CREATE TRIGGER set_offboarding_checklists_updated_at
    BEFORE UPDATE ON public.offboarding_checklists
    FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at();

DROP TRIGGER IF EXISTS set_offboarding_clearances_updated_at ON public.offboarding_clearances;
CREATE TRIGGER set_offboarding_clearances_updated_at
    BEFORE UPDATE ON public.offboarding_clearances
    FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at();

DROP TRIGGER IF EXISTS set_exit_interviews_updated_at ON public.exit_interviews;
CREATE TRIGGER set_exit_interviews_updated_at
    BEFORE UPDATE ON public.exit_interviews
    FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at();

DROP TRIGGER IF EXISTS set_generated_certificates_updated_at ON public.generated_certificates;
CREATE TRIGGER set_generated_certificates_updated_at
    BEFORE UPDATE ON public.generated_certificates
    FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at();

-- ----------------------------------------------------------------------------
-- 14. Public Certificate Verification RPC (column-restricted; NO email leaked)
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.verify_certificate(p_cert_no text)
RETURNS TABLE (
    cert_no text,
    intern_name text,
    "position" text,
    department text,
    start_date date,
    end_date date,
    duration_text text,
    issue_date date,
    signatory_name text,
    signatory_title text,
    location text,
    status text,
    version_number int
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT
        gc.cert_no,
        gc.intern_name,
        gc."position",
        gc.department,
        gc.start_date,
        gc.end_date,
        gc.duration_text,
        gc.issue_date,
        gc.signatory_name,
        gc.signatory_title,
        gc.location,
        gc.status,
        gc.version_number
    FROM public.generated_certificates gc
    WHERE lower(gc.cert_no) = lower(trim(p_cert_no))
      AND gc.status IN ('approved', 'sent', 'revoked')
    LIMIT 1;
$$;

REVOKE EXECUTE ON FUNCTION public.verify_certificate(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.verify_certificate(text) TO anon, authenticated, service_role;

-- ----------------------------------------------------------------------------
-- 15. Row Level Security (HR vs Admin separation)
-- ----------------------------------------------------------------------------
ALTER TABLE public.offboarding_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.offboarding_checklists ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.offboarding_clearances ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.offboarding_approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exit_interviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.generated_certificates ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.certificate_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.offboarding_email_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.offboarding_audit_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.offboarding_notifications ENABLE ROW LEVEL SECURITY;

-- offboarding_requests
DROP POLICY IF EXISTS "hr_admin_select_offboarding_requests" ON public.offboarding_requests;
CREATE POLICY "hr_admin_select_offboarding_requests"
    ON public.offboarding_requests FOR SELECT TO authenticated
    USING ((select public.is_hr_or_admin()));

DROP POLICY IF EXISTS "hr_admin_insert_offboarding_requests" ON public.offboarding_requests;
CREATE POLICY "hr_admin_insert_offboarding_requests"
    ON public.offboarding_requests FOR INSERT TO authenticated
    WITH CHECK ((select public.is_hr_or_admin()));

DROP POLICY IF EXISTS "hr_admin_update_offboarding_requests" ON public.offboarding_requests;
CREATE POLICY "hr_admin_update_offboarding_requests"
    ON public.offboarding_requests FOR UPDATE TO authenticated
    USING ((select public.is_hr_or_admin()))
    WITH CHECK ((select public.is_hr_or_admin()));

DROP POLICY IF EXISTS "admin_delete_offboarding_requests" ON public.offboarding_requests;
CREATE POLICY "admin_delete_offboarding_requests"
    ON public.offboarding_requests FOR DELETE TO authenticated
    USING ((select public.is_admin()));

-- offboarding_checklists
DROP POLICY IF EXISTS "hr_admin_all_offboarding_checklists" ON public.offboarding_checklists;
CREATE POLICY "hr_admin_all_offboarding_checklists"
    ON public.offboarding_checklists FOR ALL TO authenticated
    USING ((select public.is_hr_or_admin()))
    WITH CHECK ((select public.is_hr_or_admin()));

-- offboarding_clearances
DROP POLICY IF EXISTS "hr_admin_all_offboarding_clearances" ON public.offboarding_clearances;
CREATE POLICY "hr_admin_all_offboarding_clearances"
    ON public.offboarding_clearances FOR ALL TO authenticated
    USING ((select public.is_hr_or_admin()))
    WITH CHECK ((select public.is_hr_or_admin()));

-- offboarding_approvals (append-only; only Admin can record 'approved'/'rejected'/'final_verified'/'completed')
DROP POLICY IF EXISTS "hr_admin_select_offboarding_approvals" ON public.offboarding_approvals;
CREATE POLICY "hr_admin_select_offboarding_approvals"
    ON public.offboarding_approvals FOR SELECT TO authenticated
    USING ((select public.is_hr_or_admin()));

DROP POLICY IF EXISTS "hr_admin_insert_offboarding_approvals" ON public.offboarding_approvals;
CREATE POLICY "hr_admin_insert_offboarding_approvals"
    ON public.offboarding_approvals FOR INSERT TO authenticated
    WITH CHECK (
        (select public.is_admin())
        OR ((select public.is_hr_or_admin()) AND action IN ('submitted', 'resubmitted'))
    );

-- exit_interviews
DROP POLICY IF EXISTS "hr_admin_all_exit_interviews" ON public.exit_interviews;
CREATE POLICY "hr_admin_all_exit_interviews"
    ON public.exit_interviews FOR ALL TO authenticated
    USING ((select public.is_hr_or_admin()))
    WITH CHECK ((select public.is_hr_or_admin()));

-- generated_certificates
DROP POLICY IF EXISTS "hr_admin_select_generated_certificates" ON public.generated_certificates;
CREATE POLICY "hr_admin_select_generated_certificates"
    ON public.generated_certificates FOR SELECT TO authenticated
    USING ((select public.is_hr_or_admin()));

DROP POLICY IF EXISTS "hr_admin_insert_generated_certificates" ON public.generated_certificates;
CREATE POLICY "hr_admin_insert_generated_certificates"
    ON public.generated_certificates FOR INSERT TO authenticated
    WITH CHECK ((select public.is_hr_or_admin()));

DROP POLICY IF EXISTS "hr_admin_update_generated_certificates" ON public.generated_certificates;
CREATE POLICY "hr_admin_update_generated_certificates"
    ON public.generated_certificates FOR UPDATE TO authenticated
    USING ((select public.is_hr_or_admin()))
    WITH CHECK (
        (select public.is_admin())
        OR ((select public.is_hr_or_admin()) AND status <> 'revoked')
    );

DROP POLICY IF EXISTS "admin_delete_generated_certificates" ON public.generated_certificates;
CREATE POLICY "admin_delete_generated_certificates"
    ON public.generated_certificates FOR DELETE TO authenticated
    USING ((select public.is_admin()));

-- certificate_versions (append-only)
DROP POLICY IF EXISTS "hr_admin_select_certificate_versions" ON public.certificate_versions;
CREATE POLICY "hr_admin_select_certificate_versions"
    ON public.certificate_versions FOR SELECT TO authenticated
    USING ((select public.is_hr_or_admin()));

DROP POLICY IF EXISTS "hr_admin_insert_certificate_versions" ON public.certificate_versions;
CREATE POLICY "hr_admin_insert_certificate_versions"
    ON public.certificate_versions FOR INSERT TO authenticated
    WITH CHECK ((select public.is_hr_or_admin()));

-- offboarding_email_logs (append-only)
DROP POLICY IF EXISTS "hr_admin_select_offboarding_email_logs" ON public.offboarding_email_logs;
CREATE POLICY "hr_admin_select_offboarding_email_logs"
    ON public.offboarding_email_logs FOR SELECT TO authenticated
    USING ((select public.is_hr_or_admin()));

DROP POLICY IF EXISTS "hr_admin_insert_offboarding_email_logs" ON public.offboarding_email_logs;
CREATE POLICY "hr_admin_insert_offboarding_email_logs"
    ON public.offboarding_email_logs FOR INSERT TO authenticated
    WITH CHECK ((select public.is_hr_or_admin()));

-- offboarding_audit_logs (append-only)
DROP POLICY IF EXISTS "hr_admin_select_offboarding_audit_logs" ON public.offboarding_audit_logs;
CREATE POLICY "hr_admin_select_offboarding_audit_logs"
    ON public.offboarding_audit_logs FOR SELECT TO authenticated
    USING ((select public.is_hr_or_admin()));

DROP POLICY IF EXISTS "hr_admin_insert_offboarding_audit_logs" ON public.offboarding_audit_logs;
CREATE POLICY "hr_admin_insert_offboarding_audit_logs"
    ON public.offboarding_audit_logs FOR INSERT TO authenticated
    WITH CHECK ((select public.is_hr_or_admin()));

-- offboarding_notifications
DROP POLICY IF EXISTS "hr_admin_all_offboarding_notifications" ON public.offboarding_notifications;
CREATE POLICY "hr_admin_all_offboarding_notifications"
    ON public.offboarding_notifications FOR ALL TO authenticated
    USING ((select public.is_hr_or_admin()))
    WITH CHECK ((select public.is_hr_or_admin()));

-- ----------------------------------------------------------------------------
-- 16. Table Grants
-- ----------------------------------------------------------------------------
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
    public.offboarding_requests,
    public.offboarding_checklists,
    public.offboarding_clearances,
    public.offboarding_approvals,
    public.exit_interviews,
    public.generated_certificates,
    public.certificate_versions,
    public.offboarding_email_logs,
    public.offboarding_audit_logs,
    public.offboarding_notifications
TO authenticated, service_role;

NOTIFY pgrst, 'reload schema';
