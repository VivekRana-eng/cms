"""F13CMS — Offboarding workflow definitions, repository service & email automation."""

from __future__ import annotations

import os
import re
import smtplib
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from urllib.parse import quote

from certificate_gen import (
    compute_duration_text,
    default_certificate_paragraphs,
    format_short_date,
    generate_cert_no,
    generate_certificate_pdf,
)
from config import settings
from db import CMSDatabaseError, CMSValidationError, _extract_error_message

BASE_DIR = Path(__file__).resolve().parent
LOCAL_CERTS_DIR = (
    Path(tempfile.gettempdir()) / "f13cms_generated_certs"
    if os.getenv("VERCEL")
    else BASE_DIR / "generated_certs"
)

# ----------------------------------------------------------------------------
# Complete 16-Status Timeline Definitions
# ----------------------------------------------------------------------------
OFFBOARDING_STATUSES: list[dict[str, str]] = [
    {"key": "draft", "label": "Offboarding Draft", "tone": "draft"},
    {"key": "submitted", "label": "Submitted to Admin", "tone": "info"},
    {"key": "pending_admin", "label": "Pending Admin Approval", "tone": "warning"},
    {"key": "requires_revision", "label": "Requires HR Revision", "tone": "danger"},
    {"key": "approved", "label": "Approved", "tone": "success"},
    {"key": "clearance_in_progress", "label": "Clearance In Progress", "tone": "info"},
    {"key": "dept_clearance_pending", "label": "Department Clearance Pending", "tone": "warning"},
    {"key": "hr_clearance_pending", "label": "HR Clearance Pending", "tone": "warning"},
    {"key": "it_clearance_pending", "label": "IT Clearance Pending", "tone": "warning"},
    {"key": "finance_clearance_pending", "label": "Finance Clearance Pending", "tone": "warning"},
    {"key": "final_verification", "label": "Final Verification", "tone": "info"},
    {"key": "certificate_generation", "label": "Certificate Generation", "tone": "info"},
    {"key": "certificate_review", "label": "Certificate Awaiting HR Review", "tone": "warning"},
    {"key": "certificate_approved", "label": "Certificate Approved", "tone": "success"},
    {"key": "certificate_sent", "label": "Certificate Sent", "tone": "success"},
    {"key": "completed", "label": "Offboarding Completed", "tone": "published"},
]

STATUS_LABEL_MAP: dict[str, str] = {s["key"]: s["label"] for s in OFFBOARDING_STATUSES}
STATUS_TONE_MAP: dict[str, str] = {s["key"]: s["tone"] for s in OFFBOARDING_STATUSES}
STATUS_ORDER_MAP: dict[str, int] = {s["key"]: idx for idx, s in enumerate(OFFBOARDING_STATUSES)}

DEPARTMENT_LABELS: dict[str, str] = {
    "hr": "HR Clearance",
    "manager": "Manager / Department Clearance",
    "it": "IT Clearance",
    "finance": "Finance Clearance",
    "final": "Final Clearance",
}

DEPARTMENT_ORDER = ["hr", "manager", "it", "finance", "final"]

DEFAULT_CHECKLIST_ITEMS: list[dict[str, Any]] = [
    # HR Clearance
    {"department": "hr", "task_key": "hr_verify_details", "title": "Verify intern details", "description": "Confirm full name, email, employee/intern ID, department, and role.", "assigned_to": "HR", "is_mandatory": True, "sort_order": 1},
    {"department": "hr", "task_key": "hr_confirm_lwd", "title": "Confirm last working day", "description": "Confirm final approved working date with intern and manager.", "assigned_to": "HR", "is_mandatory": True, "sort_order": 2},
    {"department": "hr", "task_key": "hr_verify_attendance", "title": "Verify attendance and internship duration", "description": "Validate start date, end date, and attendance records.", "assigned_to": "HR", "is_mandatory": True, "sort_order": 3},
    {"department": "hr", "task_key": "hr_exit_docs", "title": "Complete exit documentation", "description": "Archive resignation/completion mail, NDA reminder, and records.", "assigned_to": "HR", "is_mandatory": True, "sort_order": 4},
    {"department": "hr", "task_key": "hr_exit_interview", "title": "Conduct exit interview where applicable", "description": "Capture structured exit interview feedback in the Exit Interview panel.", "assigned_to": "HR", "is_mandatory": False, "sort_order": 5},
    # Manager / Department Clearance
    {"department": "manager", "task_key": "mgr_handover", "title": "Confirm work handover", "description": "Ensure tasks and ongoing responsibilities are handed over cleanly.", "assigned_to": "Reporting Manager", "is_mandatory": True, "sort_order": 1},
    {"department": "manager", "task_key": "mgr_assignments", "title": "Collect pending assignments", "description": "Confirm deliverables and code/design files are submitted.", "assigned_to": "Reporting Manager", "is_mandatory": True, "sort_order": 2},
    {"department": "manager", "task_key": "mgr_documentation", "title": "Verify project documentation", "description": "Ensure project docs, credentials notes, and repos are updated.", "assigned_to": "Reporting Manager", "is_mandatory": True, "sort_order": 3},
    {"department": "manager", "task_key": "mgr_responsibilities", "title": "Confirm completion of assigned responsibilities", "description": "Department sign-off on internship responsibilities.", "assigned_to": "Reporting Manager", "is_mandatory": True, "sort_order": 4},
    # IT Clearance
    {"department": "it", "task_key": "it_equipment", "title": "Check company-provided equipment", "description": "Audit laptop, ID card, accessories, or remote assets.", "assigned_to": "IT", "is_mandatory": True, "sort_order": 1},
    {"department": "it", "task_key": "it_revoke_access", "title": "Revoke authorized company system access", "description": "Revoke cloud, Git, Slack, CMS, and internal app permissions.", "assigned_to": "IT", "is_mandatory": True, "sort_order": 2},
    {"department": "it", "task_key": "it_deactivate_accounts", "title": "Deactivate company accounts when appropriate", "description": "Archive/deactivate company email and SSO accounts per policy.", "assigned_to": "IT", "is_mandatory": True, "sort_order": 3},
    {"department": "it", "task_key": "it_confirm_return", "title": "Confirm return of assigned devices", "description": "Mark devices returned or confirmed none issued.", "assigned_to": "IT", "is_mandatory": True, "sort_order": 4},
    # Finance Clearance
    {"department": "finance", "task_key": "fin_payments", "title": "Verify pending payments or reimbursements", "description": "Check stipend, bonus, or expense reimbursement claims.", "assigned_to": "Finance", "is_mandatory": True, "sort_order": 1},
    {"department": "finance", "task_key": "fin_obligations", "title": "Check outstanding financial obligations", "description": "Confirm no pending advances or dues remain.", "assigned_to": "Finance", "is_mandatory": True, "sort_order": 2},
    {"department": "finance", "task_key": "fin_settlement", "title": "Complete applicable final settlement procedures", "description": "Record final settlement status or confirm N/A for unpaid tracks.", "assigned_to": "Finance", "is_mandatory": True, "sort_order": 3},
    # Final Clearance
    {"department": "final", "task_key": "final_mandatory_check", "title": "Verify all mandatory checklist items", "description": "Confirm HR, Manager, IT, and Finance mandatory tasks are cleared.", "assigned_to": "HR / Admin", "is_mandatory": True, "sort_order": 1},
    {"department": "final", "task_key": "final_dept_confirm", "title": "Obtain required departmental confirmations", "description": "Confirm departmental clearances have no blockers.", "assigned_to": "HR / Admin", "is_mandatory": True, "sort_order": 2},
    {"department": "final", "task_key": "final_hr_admin_verify", "title": "Complete final HR/Admin verification", "description": "Authorize certificate generation and completion.", "assigned_to": "Admin", "is_mandatory": True, "sort_order": 3},
]

OFFBOARDING_REASONS = [
    "Internship Completed",
    "Academic / Semester Commitment",
    "Converted to Full-Time Role",
    "Early Exit — Personal Reasons",
    "Early Exit — Mutual Agreement",
    "Other",
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso_date(val: Any) -> str | None:
    if not val:
        return None
    raw = str(val).strip()[:10]
    try:
        date.fromisoformat(raw)
        return raw
    except ValueError:
        return None


def parse_intern_info(candidate: dict[str, Any]) -> dict[str, str]:
    """Extract structured intern metadata from onboarding_candidates row + intern_info text."""
    info_text = str(candidate.get("intern_info") or "")

    def _match(patterns: list[str]) -> str:
        for pat in patterns:
            m = re.search(pat, info_text, re.I | re.M)
            if m:
                return m.group(1).strip()
        return ""

    role_team = _match([
        r"(?:role\s*/\s*team|position|designation)\s*[:\-]\s*([^\n]+)",
        r"^role\s*[:\-]\s*([^\n]+)",
    ])
    position = role_team
    department = str(candidate.get("department") or "").strip()
    if "·" in role_team:
        left, right = role_team.split("·", 1)
        position = left.strip()
        if not department:
            department = right.strip()
    elif " - " in role_team and not department:
        left, right = role_team.split(" - ", 1)
        position = left.strip()
        department = right.strip()

    if not department:
        department = _match([r"(?:department|team)\s*[:\-]\s*([^\n,;]+)"])

    manager = str(candidate.get("reporting_manager") or "").strip() or _match([
        r"(?:mentor\s*/\s*manager|reporting\s*manager|mentor|manager|reporting\s*to)\s*[:\-]\s*([^\n,;]+)"
    ])
    joining = _parse_iso_date(candidate.get("joining_date")) or _parse_iso_date(
        _match([r"(?:joining\s*date|joined|start\s*date)\s*[:\-]\s*(\d{4}-\d{2}-\d{2})"])
    ) or _parse_iso_date(candidate.get("activated_at"))
    duration = str(candidate.get("duration_text") or "").strip() or _match([
        r"(?:internship\s*duration|duration)\s*[:\-]\s*([^\n,;]+)"
    ])
    emp_code = str(candidate.get("employee_code") or "").strip()
    if not emp_code and candidate.get("id"):
        emp_code = f"F13-INT-{str(candidate['id']).replace('-', '')[:6].upper()}"

    return {
        "candidate_id": str(candidate.get("id") or ""),
        "employee_code": emp_code,
        "full_name": str(candidate.get("full_name") or "").strip(),
        "email": str(candidate.get("email") or "").strip().lower(),
        "position": position or "Intern",
        "department": department,
        "reporting_manager": manager,
        "joining_date": joining or "",
        "duration_text": duration,
        "pronoun": str(candidate.get("pronoun") or "they").strip().lower() or "they",
        "status": str(candidate.get("status") or ""),
    }


def _send_certificate_email(
    *,
    to_email: str,
    intern_name: str,
    position: str,
    department: str,
    cert_no: str,
    validation_url: str,
    pdf_bytes: bytes,
    start_date: str | None = None,
    end_date: str | None = None,
) -> tuple[str, str]:
    """Send Internship Completion Certificate PDF via existing SMTP configuration.

    Returns (status, error_message) where status is one of:
      'sent', 'smtp_not_configured', 'failed'
    """
    if not settings.has_smtp:
        return "smtp_not_configured", "SMTP credentials (SMTP_HOST, SMTP_USER, SMTP_PASS) are not configured in cms/.env."

    sender = settings.smtp_from or settings.smtp_user
    dept_line = f" in the {department} department" if department else ""
    date_line = ""
    if start_date and end_date:
        date_line = f" ({format_short_date(start_date)} to {format_short_date(end_date)})"

    msg = EmailMessage()
    msg["Subject"] = "Internship Completion Certificate — F13 Technologies"
    msg["From"] = sender
    msg["To"] = to_email

    body_lines = [
        f"Dear {intern_name},",
        "",
        f"Congratulations on completing your internship at F13 Technologies as {position}{dept_line}{date_line}.",
        "",
        "Thank you for your contributions and participation during your time with us. Please find your official Internship Completion Certificate attached as a PDF.",
        "",
        f"Certificate ID: {cert_no}",
    ]
    if validation_url:
        body_lines.append(f"Verify Online: {validation_url}")
    body_lines.extend([
        "",
        "If you notice any discrepancy in your certificate details, please reply to this email or contact F13 HR at info@f13.tech.",
        "",
        "We wish you all the best for your future endeavours.",
        "",
        "Warm regards,",
        "HR Team — F13 Technologies (FXIII Enhance Private Limited)",
        "47, Rao Harnath Marg, Kapashera, New Delhi - 110037",
        "Website: https://www.f13.tech | Email: info@f13.tech",
    ])
    msg.set_content("\n".join(body_lines))

    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", intern_name).strip("_") or "Intern"
    msg.add_attachment(
        pdf_bytes,
        maintype="application",
        subtype="pdf",
        filename=f"F13_Certificate_{safe_name}_{cert_no}.pdf",
    )

    try:
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=20) as server:
                server.login(settings.smtp_user, settings.smtp_pass)
                server.send_message(msg)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
                server.starttls()
                server.login(settings.smtp_user, settings.smtp_pass)
                server.send_message(msg)
        return "sent", ""
    except Exception as exc:
        return "failed", str(exc)


class OffboardingService:
    """Supabase-backed repository/service for the full F13CMS Offboarding workflow."""

    def __init__(self, client: Any, bucket: str | None = None) -> None:
        self.client = client
        self.bucket = bucket or settings.storage_bucket

    # ------------------------------------------------------------------
    # Audit & Notifications
    # ------------------------------------------------------------------
    def log_audit(
        self,
        offboarding_id: str | None,
        *,
        actor_email: str,
        actor_role: str,
        action: str,
        from_status: str = "",
        to_status: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        try:
            self.client.table("offboarding_audit_logs").insert({
                "offboarding_id": offboarding_id,
                "actor_email": (actor_email or "")[:180],
                "actor_role": (actor_role or "")[:40],
                "action": (action or "")[:120],
                "from_status": (from_status or "")[:60],
                "to_status": (to_status or "")[:60],
                "details": details or {},
            }).execute()
        except Exception:
            pass

    def notify(
        self,
        offboarding_id: str | None,
        *,
        target_role: str,
        title: str,
        message: str = "",
        category: str = "info",
    ) -> None:
        try:
            self.client.table("offboarding_notifications").insert({
                "offboarding_id": offboarding_id,
                "target_role": target_role if target_role in {"admin", "hr", "both"} else "both",
                "title": (title or "")[:160],
                "message": (message or "")[:1000],
                "category": category if category in {"info", "success", "warning", "error"} else "info",
            }).execute()
        except Exception:
            pass

    def list_notifications(self, role: str, limit: int = 20) -> list[dict[str, Any]]:
        allowed = ["admin", "both"] if role == "admin" else ["hr", "both"]
        try:
            rows = (
                self.client.table("offboarding_notifications")
                .select("*")
                .in_("target_role", allowed)
                .order("created_at", desc=True)
                .limit(limit)
                .execute()
            ).data or []
            return rows
        except Exception:
            return []

    def mark_notification_read(self, notification_id: str, actor_email: str) -> None:
        try:
            self.client.table("offboarding_notifications").update({
                "is_read": True,
                "read_by": actor_email[:180],
                "read_at": _now_iso(),
            }).eq("id", notification_id).execute()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Queries & Dashboard Metrics
    # ------------------------------------------------------------------
    def list_requests(
        self,
        *,
        search: str = "",
        status: str = "",
        department: str = "",
        last_working_day: str = "",
    ) -> list[dict[str, Any]]:
        try:
            rows = (
                self.client.table("offboarding_requests")
                .select("*")
                .order("updated_at", desc=True)
                .execute()
            ).data or []
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        # Attach certificate summary if present
        certs_by_req: dict[str, dict[str, Any]] = {}
        try:
            certs = (
                self.client.table("generated_certificates")
                .select("id,offboarding_id,cert_no,status,version_number,pdf_url,sent_at")
                .execute()
            ).data or []
            certs_by_req = {str(c["offboarding_id"]): c for c in certs if c.get("offboarding_id")}
        except Exception:
            pass

        enriched: list[dict[str, Any]] = []
        q = (search or "").strip().lower()
        st = (status or "").strip().lower()
        dept = (department or "").strip().lower()
        lwd = (last_working_day or "").strip()

        for row in rows:
            row["certificate"] = certs_by_req.get(str(row.get("id") or ""))
            row["status_label"] = STATUS_LABEL_MAP.get(row.get("status") or "", row.get("status") or "")
            row["status_tone"] = STATUS_TONE_MAP.get(row.get("status") or "", "info")
            if st and (row.get("status") or "").lower() != st:
                continue
            if dept and dept not in (row.get("department") or "").lower():
                continue
            if lwd and str(row.get("last_working_day") or "")[:10] != lwd:
                continue
            if q:
                blob = " ".join([
                    str(row.get("full_name") or ""),
                    str(row.get("email") or ""),
                    str(row.get("position") or ""),
                    str(row.get("department") or ""),
                    str(row.get("employee_code") or ""),
                ]).lower()
                if q not in blob:
                    continue
            enriched.append(row)
        return enriched

    def get_dashboard_metrics(self, rows: list[dict[str, Any]]) -> dict[str, int]:
        def _count(statuses: set[str]) -> int:
            return sum(1 for r in rows if (r.get("status") or "") in statuses)

        certs_generated = sum(1 for r in rows if r.get("certificate"))
        certs_review = sum(
            1 for r in rows if (r.get("certificate") or {}).get("status") == "awaiting_hr_review"
        )
        certs_sent = sum(
            1 for r in rows if (r.get("certificate") or {}).get("status") == "sent"
        )
        return {
            "total": len(rows),
            "pending_admin": _count({"submitted", "pending_admin"}),
            "approved": _count({"approved"}),
            "requires_revision": _count({"requires_revision"}),
            "clearance_in_progress": _count({
                "clearance_in_progress",
                "dept_clearance_pending",
                "hr_clearance_pending",
                "it_clearance_pending",
                "finance_clearance_pending",
                "final_verification",
            }),
            "pending_dept_clearance": _count({
                "dept_clearance_pending",
                "hr_clearance_pending",
                "it_clearance_pending",
                "finance_clearance_pending",
            }),
            "certificates_generated": certs_generated,
            "certificates_awaiting_review": certs_review,
            "certificates_sent": certs_sent,
            "completed": _count({"completed"}),
        }

    def list_eligible_interns(self) -> list[dict[str, Any]]:
        """Return active (and processing) onboarding interns eligible for offboarding."""
        try:
            rows = (
                self.client.table("onboarding_candidates")
                .select("*")
                .in_("status", ["active", "processing"])
                .order("full_name")
                .execute()
            ).data or []
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        return [parse_intern_info(r) for r in rows]

    def list_former_interns(self, search: str = "") -> list[dict[str, Any]]:
        try:
            rows = (
                self.client.table("onboarding_candidates")
                .select("*")
                .eq("status", "former_intern")
                .order("offboarded_at", desc=True)
                .execute()
            ).data or []
        except Exception:
            return []
        q = (search or "").strip().lower()
        out = []
        for r in rows:
            parsed = parse_intern_info(r)
            parsed["offboarded_at"] = r.get("offboarded_at") or r.get("updated_at") or ""
            parsed["signed_doc_url"] = r.get("signed_doc_url") or ""
            parsed["signed_doc_name"] = r.get("signed_doc_name") or ""
            if q and q not in (parsed["full_name"] + " " + parsed["email"] + " " + parsed["department"] + " " + parsed["position"]).lower():
                continue
            out.append(parsed)
        return out

    def get_detail(self, offboarding_id: str) -> dict[str, Any] | None:
        try:
            rows = (
                self.client.table("offboarding_requests")
                .select("*")
                .eq("id", offboarding_id)
                .limit(1)
                .execute()
            ).data or []
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        if not rows:
            return None
        req = rows[0]
        req["status_label"] = STATUS_LABEL_MAP.get(req.get("status") or "", req.get("status") or "")
        req["status_tone"] = STATUS_TONE_MAP.get(req.get("status") or "", "info")
        req["status_index"] = STATUS_ORDER_MAP.get(req.get("status") or "", 0)

        def _safe_list(table: str, order_col: str = "created_at", desc: bool = True) -> list[dict[str, Any]]:
            try:
                return (
                    self.client.table(table)
                    .select("*")
                    .eq("offboarding_id", offboarding_id)
                    .order(order_col, desc=desc)
                    .execute()
                ).data or []
            except Exception:
                return []

        def _safe_candidate() -> dict[str, Any] | None:
            if not req.get("candidate_id"):
                return None
            try:
                crows = (
                    self.client.table("onboarding_candidates")
                    .select("*")
                    .eq("id", req["candidate_id"])
                    .limit(1)
                    .execute()
                ).data or []
                return crows[0] if crows else None
            except Exception:
                return None

        # Fetch all related child tables in parallel (cuts ~9 sequential roundtrips -> 1 wave!)
        with ThreadPoolExecutor(max_workers=6) as pool:
            f_chk = pool.submit(_safe_list, "offboarding_checklists", "sort_order", False)
            f_clr = pool.submit(_safe_list, "offboarding_clearances", "created_at", False)
            f_app = pool.submit(_safe_list, "offboarding_approvals", "created_at", True)
            f_ei = pool.submit(_safe_list, "exit_interviews", "created_at", True)
            f_crt = pool.submit(_safe_list, "generated_certificates", "created_at", True)
            f_ver = pool.submit(_safe_list, "certificate_versions", "version_number", True)
            f_eml = pool.submit(_safe_list, "offboarding_email_logs", "created_at", True)
            f_aud = pool.submit(_safe_list, "offboarding_audit_logs", "created_at", True)
            f_cand = pool.submit(_safe_candidate)
            checklists = f_chk.result()
            clearances = f_clr.result()
            approvals = f_app.result()
            exit_interviews = f_ei.result()
            certs = f_crt.result()
            cert_versions = f_ver.result()
            email_logs = f_eml.result()
            audit_logs = f_aud.result()
            candidate = f_cand.result()

        grouped_checklists: dict[str, list[dict[str, Any]]] = {d: [] for d in DEPARTMENT_ORDER}
        for item in checklists:
            grouped_checklists.setdefault(item.get("department") or "hr", []).append(item)

        clearances_map = {str(c.get("department")): c for c in clearances}

        return {
            "request": req,
            "candidate": candidate,
            "checklists": checklists,
            "grouped_checklists": grouped_checklists,
            "clearances": clearances_map,
            "approvals": approvals,
            "exit_interview": exit_interviews[0] if exit_interviews else None,
            "certificate": certs[0] if certs else None,
            "certificate_versions": cert_versions,
            "email_logs": email_logs,
            "audit_logs": audit_logs,
        }

    # ------------------------------------------------------------------
    # Create / Update / Submit / Approve / Reject
    # ------------------------------------------------------------------
    def create_request(
        self,
        *,
        candidate_id: str,
        last_working_day: str,
        reason: str,
        exit_remarks: str = "",
        additional_comments: str = "",
        handover_info: str = "",
        pronoun: str = "",
        submit_action: str = "submit",
        actor_email: str,
        actor_role: str,
    ) -> dict[str, Any]:
        if not candidate_id:
            raise CMSValidationError("Please select an intern from the database.")
        try:
            crows = (
                self.client.table("onboarding_candidates")
                .select("*")
                .eq("id", candidate_id)
                .limit(1)
                .execute()
            ).data or []
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc
        if not crows:
            raise CMSValidationError("Selected intern record was not found.")

        info = parse_intern_info(crows[0])
        if not info["full_name"] or not info["email"]:
            raise CMSValidationError("Selected intern record is missing name or email.")

        # Prevent duplicate active offboarding request for same intern
        try:
            existing = (
                self.client.table("offboarding_requests")
                .select("id,status")
                .eq("candidate_id", candidate_id)
                .execute()
            ).data or []
            open_req = next((r for r in existing if r.get("status") != "completed"), None)
            if open_req:
                raise CMSValidationError(
                    "An active offboarding request already exists for this intern."
                )
        except CMSValidationError:
            raise
        except Exception:
            pass

        lwd = _parse_iso_date(last_working_day)
        if submit_action == "submit" and not lwd:
            raise CMSValidationError("Last working day is required before submitting to Admin.")
        reason_clean = (reason or "").strip()
        if submit_action == "submit" and not reason_clean:
            raise CMSValidationError("Offboarding reason is required before submitting to Admin.")

        dur = info["duration_text"] or compute_duration_text(info["joining_date"], lwd)
        pr_val = (pronoun or info["pronoun"] or "they").strip().lower()
        if pr_val not in {"he", "she", "they"}:
            pr_val = "they"
        status = "pending_admin" if submit_action == "submit" else "draft"
        now_iso = _now_iso()

        payload: dict[str, Any] = {
            "candidate_id": candidate_id,
            "employee_code": info["employee_code"],
            "full_name": info["full_name"],
            "email": info["email"],
            "position": info["position"],
            "department": info["department"],
            "reporting_manager": info["reporting_manager"],
            "joining_date": info["joining_date"] or None,
            "duration_text": dur,
            "pronoun": pr_val,
            "last_working_day": lwd,
            "reason": reason_clean,
            "exit_remarks": (exit_remarks or "").strip()[:4000],
            "additional_comments": (additional_comments or "").strip()[:4000],
            "handover_info": (handover_info or "").strip()[:4000],
            "status": status,
            "submitted_by": actor_email,
            "submitted_at": now_iso if status == "pending_admin" else None,
        }
        try:
            res = self.client.table("offboarding_requests").insert(payload).execute()
            created = (res.data or [payload])[0]
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        req_id = created.get("id")
        if status == "pending_admin":
            self.client.table("offboarding_approvals").insert({
                "offboarding_id": req_id,
                "action": "submitted",
                "actor_email": actor_email,
                "actor_role": actor_role,
                "feedback": reason_clean,
            }).execute()
            self.notify(
                req_id,
                target_role="admin",
                title=f"New offboarding request: {info['full_name']}",
                message=f"Submitted by {actor_email} — Last working day: {lwd or 'TBD'}.",
                category="warning",
            )
        self.log_audit(
            req_id,
            actor_email=actor_email,
            actor_role=actor_role,
            action="create_offboarding_request",
            from_status="",
            to_status=status,
            details={"candidate_id": candidate_id, "reason": reason_clean, "last_working_day": lwd},
        )
        return created

    def update_and_resubmit(
        self,
        offboarding_id: str,
        *,
        last_working_day: str,
        reason: str,
        exit_remarks: str = "",
        additional_comments: str = "",
        handover_info: str = "",
        department: str = "",
        position: str = "",
        reporting_manager: str = "",
        pronoun: str = "they",
        submit: bool = True,
        actor_email: str,
        actor_role: str,
    ) -> dict[str, Any]:
        detail = self.get_detail(offboarding_id)
        if not detail:
            raise CMSValidationError("Offboarding request not found.")
        req = detail["request"]
        prev_status = str(req.get("status") or "")
        lwd = _parse_iso_date(last_working_day)
        if submit and not lwd:
            raise CMSValidationError("Last working day is required.")
        if submit and not (reason or "").strip():
            raise CMSValidationError("Offboarding reason is required.")

        dur = compute_duration_text(req.get("joining_date"), lwd) or req.get("duration_text") or ""
        pr_val = pronoun if pronoun in {"he", "she", "they"} else "they"
        new_status = "pending_admin" if submit else prev_status
        now_iso = _now_iso()
        patch: dict[str, Any] = {
            "last_working_day": lwd,
            "reason": (reason or "").strip(),
            "exit_remarks": (exit_remarks or "").strip()[:4000],
            "additional_comments": (additional_comments or "").strip()[:4000],
            "handover_info": (handover_info or "").strip()[:4000],
            "pronoun": pr_val,
            "duration_text": dur,
            "status": new_status,
            "updated_at": now_iso,
        }
        if department.strip():
            patch["department"] = department.strip()[:120]
        if position.strip():
            patch["position"] = position.strip()[:160]
        if reporting_manager.strip():
            patch["reporting_manager"] = reporting_manager.strip()[:120]
        if submit:
            patch["submitted_at"] = now_iso
            patch["submitted_by"] = actor_email

        try:
            res = (
                self.client.table("offboarding_requests")
                .update(patch)
                .eq("id", offboarding_id)
                .execute()
            )
            updated = (res.data or [patch])[0]
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        if submit:
            action_name = "resubmitted" if prev_status == "requires_revision" else "submitted"
            self.client.table("offboarding_approvals").insert({
                "offboarding_id": offboarding_id,
                "action": action_name,
                "actor_email": actor_email,
                "actor_role": actor_role,
                "feedback": (reason or "").strip(),
            }).execute()
            self.notify(
                offboarding_id,
                target_role="admin",
                title=f"Offboarding {action_name}: {req.get('full_name')}",
                message=f"{actor_email} {action_name} the offboarding request for review.",
                category="info",
            )
        self.log_audit(
            offboarding_id,
            actor_email=actor_email,
            actor_role=actor_role,
            action="update_offboarding_request",
            from_status=prev_status,
            to_status=new_status,
        )
        return updated

    def _seed_checklists(self, offboarding_id: str, reporting_manager: str = "") -> None:
        """Create standard 5-department clearance checklist idempotently."""
        rows = []
        for item in DEFAULT_CHECKLIST_ITEMS:
            assignee = item["assigned_to"]
            if item["department"] == "manager" and reporting_manager:
                assignee = reporting_manager
            rows.append({
                "offboarding_id": offboarding_id,
                "department": item["department"],
                "task_key": item["task_key"],
                "title": item["title"],
                "description": item["description"],
                "is_mandatory": item["is_mandatory"],
                "assigned_to": assignee,
                "status": "pending",
                "sort_order": item["sort_order"],
            })
        try:
            self.client.table("offboarding_checklists").upsert(
                rows, on_conflict="offboarding_id,task_key"
            ).execute()
        except Exception as exc:
            raise CMSDatabaseError(_extract_error_message(exc)) from exc

        clr_rows = [
            {"offboarding_id": offboarding_id, "department": d, "status": "pending"}
            for d in DEPARTMENT_ORDER
        ]
        try:
            self.client.table("offboarding_clearances").upsert(
                clr_rows, on_conflict="offboarding_id,department"
            ).execute()
        except Exception:
            pass

    def approve_request(
        self, offboarding_id: str, *, actor_email: str, feedback: str = ""
    ) -> dict[str, Any]:
        detail = self.get_detail(offboarding_id)
        if not detail:
            raise CMSValidationError("Offboarding request not found.")
        req = detail["request"]
        prev_status = str(req.get("status") or "")
        now_iso = _now_iso()

        self._seed_checklists(offboarding_id, reporting_manager=req.get("reporting_manager") or "")

        patch = {
            "status": "clearance_in_progress",
            "admin_feedback": (feedback or "").strip(),
            "reviewed_by": actor_email,
            "reviewed_at": now_iso,
            "updated_at": now_iso,
        }
        res = (
            self.client.table("offboarding_requests")
            .update(patch)
            .eq("id", offboarding_id)
            .execute()
        )
        self.client.table("offboarding_approvals").insert({
            "offboarding_id": offboarding_id,
            "action": "approved",
            "actor_email": actor_email,
            "actor_role": "admin",
            "feedback": (feedback or "Approved — clearance checklist initiated.").strip(),
        }).execute()
        self.notify(
            offboarding_id,
            target_role="hr",
            title=f"Offboarding approved: {req.get('full_name')}",
            message="Admin approved the request. Complete HR, Manager, IT, Finance & Final clearance checklists.",
            category="success",
        )
        self.log_audit(
            offboarding_id,
            actor_email=actor_email,
            actor_role="admin",
            action="approve_offboarding_request",
            from_status=prev_status,
            to_status="clearance_in_progress",
            details={"feedback": feedback},
        )
        return (res.data or [patch])[0]

    def reject_request(
        self, offboarding_id: str, *, actor_email: str, feedback: str
    ) -> dict[str, Any]:
        fb = (feedback or "").strip()
        if not fb:
            raise CMSValidationError("Mandatory feedback is required when rejecting a request.")
        detail = self.get_detail(offboarding_id)
        if not detail:
            raise CMSValidationError("Offboarding request not found.")
        req = detail["request"]
        prev_status = str(req.get("status") or "")
        now_iso = _now_iso()

        patch = {
            "status": "requires_revision",
            "admin_feedback": fb[:2000],
            "reviewed_by": actor_email,
            "reviewed_at": now_iso,
            "updated_at": now_iso,
        }
        res = (
            self.client.table("offboarding_requests")
            .update(patch)
            .eq("id", offboarding_id)
            .execute()
        )
        self.client.table("offboarding_approvals").insert({
            "offboarding_id": offboarding_id,
            "action": "rejected",
            "actor_email": actor_email,
            "actor_role": "admin",
            "feedback": fb[:2000],
        }).execute()
        self.notify(
            offboarding_id,
            target_role="hr",
            title=f"Revision needed: {req.get('full_name')}",
            message=f"Admin rejected the offboarding request: {fb}",
            category="error",
        )
        self.log_audit(
            offboarding_id,
            actor_email=actor_email,
            actor_role="admin",
            action="reject_offboarding_request",
            from_status=prev_status,
            to_status="requires_revision",
            details={"feedback": fb},
        )
        return (res.data or [patch])[0]

    # ------------------------------------------------------------------
    # Checklist & Departmental Clearance Rollups
    # ------------------------------------------------------------------
    def update_checklist_item(
        self,
        offboarding_id: str,
        item_id: str,
        *,
        status: str,
        comments: str = "",
        assigned_to: str = "",
        actor_email: str,
        actor_role: str,
    ) -> str:
        st = (status or "pending").strip().lower()
        if st not in {"pending", "in_progress", "completed", "na"}:
            raise CMSValidationError("Invalid checklist item status.")
        now_iso = _now_iso()
        patch: dict[str, Any] = {
            "status": st,
            "comments": (comments or "").strip()[:1000],
            "updated_at": now_iso,
        }
        if assigned_to.strip():
            patch["assigned_to"] = assigned_to.strip()[:120]
        if st in {"completed", "na"}:
            patch["completed_by"] = actor_email
            patch["completed_at"] = now_iso
        else:
            patch["completed_by"] = ""
            patch["completed_at"] = None

        self.client.table("offboarding_checklists").update(patch).eq("id", item_id).eq(
            "offboarding_id", offboarding_id
        ).execute()

        new_req_status = self._recompute_clearance_status(
            offboarding_id, actor_email=actor_email, actor_role=actor_role
        )
        self.log_audit(
            offboarding_id,
            actor_email=actor_email,
            actor_role=actor_role,
            action="update_checklist_item",
            to_status=new_req_status,
            details={"item_id": item_id, "item_status": st, "comments": comments},
        )
        return new_req_status

    def _recompute_clearance_status(
        self, offboarding_id: str, *, actor_email: str, actor_role: str
    ) -> str:
        detail = self.get_detail(offboarding_id)
        if not detail:
            return ""
        req = detail["request"]
        grouped = detail["grouped_checklists"]
        now_iso = _now_iso()

        dept_cleared: dict[str, bool] = {}
        for dept in DEPARTMENT_ORDER:
            items = grouped.get(dept, [])
            mandatory = [i for i in items if i.get("is_mandatory")]
            all_done = bool(items) and all(i.get("status") in {"completed", "na"} for i in mandatory)
            any_started = any(i.get("status") in {"in_progress", "completed", "na"} for i in items)
            dept_cleared[dept] = all_done
            clr_status = "cleared" if all_done else ("in_progress" if any_started else "pending")
            self.client.table("offboarding_clearances").upsert({
                "offboarding_id": offboarding_id,
                "department": dept,
                "status": clr_status,
                "verified_by": actor_email if all_done else "",
                "verified_at": now_iso if all_done else None,
                "updated_at": now_iso,
            }, on_conflict="offboarding_id,department").execute()

        current = str(req.get("status") or "")
        # Do not regress requests already past final verification/certificate stages
        if current in {
            "certificate_generation",
            "certificate_review",
            "certificate_approved",
            "certificate_sent",
            "completed",
        }:
            return current

        all_four_cleared = all(dept_cleared.get(d) for d in ("hr", "manager", "it", "finance"))
        if all_four_cleared and dept_cleared.get("final"):
            new_status = "certificate_generation"
            self.notify(
                offboarding_id,
                target_role="both",
                title=f"Clearance complete: {req.get('full_name')}",
                message="All mandatory clearances verified. Ready for certificate generation.",
                category="success",
            )
        elif all_four_cleared:
            new_status = "final_verification"
            self.notify(
                offboarding_id,
                target_role="admin",
                title=f"Final clearance ready: {req.get('full_name')}",
                message="HR, Manager, IT, and Finance clearances are complete. Final verification required.",
                category="info",
            )
        elif not dept_cleared.get("hr"):
            new_status = "hr_clearance_pending"
        elif not dept_cleared.get("manager"):
            new_status = "dept_clearance_pending"
        elif not dept_cleared.get("it"):
            new_status = "it_clearance_pending"
        elif not dept_cleared.get("finance"):
            new_status = "finance_clearance_pending"
        else:
            new_status = "clearance_in_progress"

        if new_status != current:
            self.client.table("offboarding_requests").update({
                "status": new_status,
                "updated_at": now_iso,
            }).eq("id", offboarding_id).execute()
        return new_status

    def save_exit_interview(
        self,
        offboarding_id: str,
        *,
        conducted_by: str,
        interview_date: str,
        feedback_summary: str,
        strengths: str,
        improvements: str,
        rehire_eligible: str,
        notes: str,
        actor_email: str,
        actor_role: str,
    ) -> dict[str, Any]:
        rehire_val: bool | None = None
        if rehire_eligible == "yes":
            rehire_val = True
        elif rehire_eligible == "no":
            rehire_val = False
        payload = {
            "offboarding_id": offboarding_id,
            "conducted_by": (conducted_by or actor_email).strip()[:180],
            "interview_date": _parse_iso_date(interview_date),
            "feedback_summary": (feedback_summary or "").strip()[:4000],
            "strengths": (strengths or "").strip()[:2000],
            "improvements": (improvements or "").strip()[:2000],
            "rehire_eligible": rehire_val,
            "notes": (notes or "").strip()[:2000],
            "updated_at": _now_iso(),
        }
        res = self.client.table("exit_interviews").upsert(
            payload, on_conflict="offboarding_id"
        ).execute()
        self.log_audit(
            offboarding_id,
            actor_email=actor_email,
            actor_role=actor_role,
            action="save_exit_interview",
        )
        return (res.data or [payload])[0]

    # ------------------------------------------------------------------
    # Certificate Generation, Versioning, Storage & Review
    # ------------------------------------------------------------------
    def _store_pdf(
        self, offboarding_id: str, cert_no: str, version_number: int, pdf_bytes: bytes
    ) -> tuple[str, str, str]:
        """Save PDF to Supabase Storage (with local disk fallback). Returns (path, url, storage_status)."""
        storage_path = f"certificates/{offboarding_id}/F13_Certificate_{cert_no}_v{version_number}.pdf"
        try:
            storage = self.client.storage.from_(self.bucket)
            storage.upload(
                path=storage_path,
                file=pdf_bytes,
                file_options={"content-type": "application/pdf", "upsert": "true"},
            )
            pub_resp = storage.get_public_url(storage_path)
            if isinstance(pub_resp, dict):
                url = pub_resp.get("publicUrl") or pub_resp.get("public_url") or ""
            else:
                url = str(pub_resp or "")
            if not url:
                url = (
                    f"{settings.supabase_url}/storage/v1/object/public/"
                    f"{quote(self.bucket)}/{quote(storage_path)}"
                )
            # Also save local copy for instant serving/email attachment
            LOCAL_CERTS_DIR.mkdir(parents=True, exist_ok=True)
            (LOCAL_CERTS_DIR / f"{cert_no}_v{version_number}.pdf").write_bytes(pdf_bytes)
            return storage_path, url, "supabase"
        except Exception:
            LOCAL_CERTS_DIR.mkdir(parents=True, exist_ok=True)
            local_file = LOCAL_CERTS_DIR / f"{cert_no}_v{version_number}.pdf"
            local_file.write_bytes(pdf_bytes)
            return str(local_file), f"/offboarding/{offboarding_id}/certificate/pdf", "local"

    def generate_or_regenerate_certificate(
        self,
        offboarding_id: str,
        *,
        base_url: str,
        actor_email: str,
        actor_role: str,
        intern_name: str = "",
        position: str = "",
        department: str = "",
        start_date: str = "",
        end_date: str = "",
        duration_text: str = "",
        issue_date: str = "",
        pronoun: str = "",
        body_paragraph_1: str = "",
        body_paragraph_2: str = "",
        signatory_name: str = "Kartik Kharbanda",
        signatory_title: str = "Co-founder & Director",
        location: str = "New Delhi - IN",
        change_reason: str = "Initial certificate generation",
    ) -> dict[str, Any]:
        detail = self.get_detail(offboarding_id)
        if not detail:
            raise CMSValidationError("Offboarding request not found.")
        req = detail["request"]
        existing = detail["certificate"]

        eff_name = (intern_name or (existing or {}).get("intern_name") or req.get("full_name") or "").strip()
        eff_pos = (position or (existing or {}).get("position") or req.get("position") or "Intern").strip()
        eff_dept = (department if department != "" else ((existing or {}).get("department") or req.get("department") or "")).strip()
        eff_start = _parse_iso_date(start_date) or _parse_iso_date((existing or {}).get("start_date")) or _parse_iso_date(req.get("joining_date"))
        eff_end = _parse_iso_date(end_date) or _parse_iso_date((existing or {}).get("end_date")) or _parse_iso_date(req.get("last_working_day"))
        eff_dur = (duration_text or compute_duration_text(eff_start, eff_end) or (existing or {}).get("duration_text") or req.get("duration_text") or "").strip()
        eff_issue = _parse_iso_date(issue_date) or date.today().isoformat()
        eff_pronoun = (pronoun or (existing or {}).get("pronoun") or req.get("pronoun") or "they").strip().lower()
        if eff_pronoun not in {"he", "she", "they"}:
            eff_pronoun = "they"

        p1_def, p2_def = default_certificate_paragraphs(
            intern_name=eff_name,
            position=eff_pos,
            department=eff_dept,
            start_date=eff_start,
            end_date=eff_end,
            pronoun=eff_pronoun,
        )
        eff_p1 = (body_paragraph_1 or "").strip() or p1_def
        eff_p2 = (body_paragraph_2 or "").strip() or p2_def

        cert_no = (existing or {}).get("cert_no") or generate_cert_no(7)
        version_number = int((existing or {}).get("version_number") or 0) + 1
        validation_url = f"{base_url.rstrip('/')}/validate/{cert_no}"

        pdf_bytes = generate_certificate_pdf(
            cert_no=cert_no,
            intern_name=eff_name,
            position=eff_pos,
            department=eff_dept,
            start_date=eff_start,
            end_date=eff_end,
            duration_text=eff_dur,
            issue_date=eff_issue,
            pronoun=eff_pronoun,
            body_paragraph_1=eff_p1,
            body_paragraph_2=eff_p2,
            signatory_name=signatory_name.strip() or "Kartik Kharbanda",
            signatory_title=signatory_title.strip() or "Co-founder & Director",
            location=location.strip() or "New Delhi - IN",
            validation_url=validation_url,
        )

        storage_path, pdf_url, storage_status = self._store_pdf(
            offboarding_id, cert_no, version_number, pdf_bytes
        )
        now_iso = _now_iso()
        cert_payload: dict[str, Any] = {
            "offboarding_id": offboarding_id,
            "cert_no": cert_no,
            "intern_name": eff_name,
            "position": eff_pos,
            "department": eff_dept,
            "start_date": eff_start,
            "end_date": eff_end,
            "duration_text": eff_dur,
            "issue_date": eff_issue,
            "pronoun": eff_pronoun,
            "body_paragraph_1": eff_p1,
            "body_paragraph_2": eff_p2,
            "signatory_name": signatory_name.strip() or "Kartik Kharbanda",
            "signatory_title": signatory_title.strip() or "Co-founder & Director",
            "location": location.strip() or "New Delhi - IN",
            "validation_url": validation_url,
            "pdf_storage_path": storage_path,
            "pdf_url": pdf_url,
            "storage_status": storage_status,
            "version_number": version_number,
            "status": "awaiting_hr_review",
            "hr_reviewed_by": "",
            "hr_reviewed_at": None,
            "hr_review_notes": "",
            "created_by": actor_email,
            "updated_at": now_iso,
        }

        if existing:
            res = (
                self.client.table("generated_certificates")
                .update(cert_payload)
                .eq("id", existing["id"])
                .execute()
            )
            saved_cert = (res.data or [cert_payload])[0]
        else:
            res = self.client.table("generated_certificates").insert(cert_payload).execute()
            saved_cert = (res.data or [cert_payload])[0]

        self.client.table("certificate_versions").insert({
            "certificate_id": saved_cert["id"],
            "offboarding_id": offboarding_id,
            "version_number": version_number,
            "snapshot": {
                "cert_no": cert_no,
                "intern_name": eff_name,
                "position": eff_pos,
                "department": eff_dept,
                "start_date": eff_start,
                "end_date": eff_end,
                "duration_text": eff_dur,
                "issue_date": eff_issue,
                "pronoun": eff_pronoun,
                "body_paragraph_1": eff_p1,
                "body_paragraph_2": eff_p2,
                "signatory_name": cert_payload["signatory_name"],
                "signatory_title": cert_payload["signatory_title"],
            },
            "pdf_storage_path": storage_path,
            "pdf_url": pdf_url,
            "change_reason": (change_reason or "Certificate generated").strip()[:300],
            "created_by": actor_email,
        }).execute()

        prev_status = str(req.get("status") or "")
        self.client.table("offboarding_requests").update({
            "status": "certificate_review",
            "updated_at": now_iso,
        }).eq("id", offboarding_id).execute()

        self.notify(
            offboarding_id,
            target_role="hr",
            title=f"Certificate ready for review: {eff_name}",
            message=f"Certificate {cert_no} (v{version_number}) generated and awaiting HR review before sending.",
            category="info",
        )
        self.log_audit(
            offboarding_id,
            actor_email=actor_email,
            actor_role=actor_role,
            action="generate_certificate" if not existing else "regenerate_certificate",
            from_status=prev_status,
            to_status="certificate_review",
            details={"cert_no": cert_no, "version": version_number, "storage_status": storage_status},
        )
        return saved_cert

    def review_certificate(
        self,
        offboarding_id: str,
        *,
        decision: str,
        notes: str = "",
        actor_email: str,
        actor_role: str,
    ) -> dict[str, Any]:
        detail = self.get_detail(offboarding_id)
        if not detail or not detail["certificate"]:
            raise CMSValidationError("Generate the certificate before reviewing it.")
        cert = detail["certificate"]
        req = detail["request"]
        now_iso = _now_iso()

        if decision == "approve":
            new_cert_status = "approved"
            new_req_status = "certificate_approved"
        elif decision == "request_changes":
            if not (notes or "").strip():
                raise CMSValidationError("Please describe what needs correction.")
            new_cert_status = "changes_requested"
            new_req_status = "certificate_generation"
        else:
            raise CMSValidationError("Invalid certificate review decision.")

        res = self.client.table("generated_certificates").update({
            "status": new_cert_status,
            "hr_reviewed_by": actor_email,
            "hr_reviewed_at": now_iso,
            "hr_review_notes": (notes or "").strip()[:1000],
            "updated_at": now_iso,
        }).eq("id", cert["id"]).execute()

        self.client.table("offboarding_requests").update({
            "status": new_req_status,
            "updated_at": now_iso,
        }).eq("id", offboarding_id).execute()

        self.log_audit(
            offboarding_id,
            actor_email=actor_email,
            actor_role=actor_role,
            action=f"certificate_{decision}",
            from_status=str(req.get("status") or ""),
            to_status=new_req_status,
            details={"cert_no": cert["cert_no"], "notes": notes},
        )
        return (res.data or [cert])[0]

    def get_certificate_pdf_bytes(self, offboarding_id: str, version: int | None = None) -> tuple[bytes, str]:
        """Return (pdf_bytes, download_filename) — always regenerates cleanly if file missing."""
        detail = self.get_detail(offboarding_id)
        if not detail or not detail["certificate"]:
            raise CMSValidationError("Certificate has not been generated yet.")
        cert = detail["certificate"]
        snap = cert
        ver = int(cert.get("version_number") or 1)
        if version is not None:
            found = next(
                (v for v in detail["certificate_versions"] if int(v.get("version_number") or 0) == version),
                None,
            )
            if found and isinstance(found.get("snapshot"), dict):
                snap = {**cert, **found["snapshot"]}
                ver = version

        cert_no = str(snap.get("cert_no") or cert.get("cert_no"))
        local_path = LOCAL_CERTS_DIR / f"{cert_no}_v{ver}.pdf"
        safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", str(snap.get("intern_name") or "Intern")).strip("_") or "Intern"
        fname = f"F13_Certificate_{safe_name}_{cert_no}_v{ver}.pdf"
        if local_path.exists():
            return local_path.read_bytes(), fname

        pdf_bytes = generate_certificate_pdf(
            cert_no=cert_no,
            intern_name=str(snap.get("intern_name") or ""),
            position=str(snap.get("position") or "Intern"),
            department=str(snap.get("department") or ""),
            start_date=snap.get("start_date"),
            end_date=snap.get("end_date"),
            duration_text=str(snap.get("duration_text") or ""),
            issue_date=snap.get("issue_date"),
            pronoun=str(snap.get("pronoun") or "they"),
            body_paragraph_1=str(snap.get("body_paragraph_1") or ""),
            body_paragraph_2=str(snap.get("body_paragraph_2") or ""),
            signatory_name=str(snap.get("signatory_name") or "Kartik Kharbanda"),
            signatory_title=str(snap.get("signatory_title") or "Co-founder & Director"),
            location=str(snap.get("location") or "New Delhi - IN"),
            validation_url=str(cert.get("validation_url") or ""),
        )
        LOCAL_CERTS_DIR.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(pdf_bytes)
        return pdf_bytes, fname

    def send_certificate_email_to_intern(
        self,
        offboarding_id: str,
        *,
        actor_email: str,
        actor_role: str,
        allow_retry: bool = False,
    ) -> tuple[str, str]:
        detail = self.get_detail(offboarding_id)
        if not detail or not detail["certificate"]:
            raise CMSValidationError("Generate the certificate first.")
        cert = detail["certificate"]
        req = detail["request"]

        # Enforce HR review authorization before sending
        if cert.get("status") not in {"approved", "sent"}:
            raise CMSValidationError(
                "HR must review and approve the certificate before sending it to the intern."
            )
        # Duplicate-send prevention
        if cert.get("status") == "sent" and not allow_retry:
            raise CMSValidationError(
                "This certificate has already been emailed to the intern. Use Retry only if resending is needed."
            )

        pdf_bytes, _ = self.get_certificate_pdf_bytes(offboarding_id)
        recipient = str(req.get("email") or "").strip().lower()
        attempt_no = len(detail["email_logs"]) + 1
        idem_key = f"cert:{cert['id']}:v{cert['version_number']}:a{attempt_no}:{uuid.uuid4().hex[:6]}"
        subject = "Internship Completion Certificate — F13 Technologies"

        email_status, err_msg = _send_certificate_email(
            to_email=recipient,
            intern_name=str(cert.get("intern_name") or req.get("full_name") or ""),
            position=str(cert.get("position") or req.get("position") or "Intern"),
            department=str(cert.get("department") or req.get("department") or ""),
            cert_no=str(cert.get("cert_no")),
            validation_url=str(cert.get("validation_url") or ""),
            pdf_bytes=pdf_bytes,
            start_date=cert.get("start_date"),
            end_date=cert.get("end_date"),
        )
        now_iso = _now_iso()
        self.client.table("offboarding_email_logs").insert({
            "offboarding_id": offboarding_id,
            "certificate_id": cert["id"],
            "recipient_email": recipient,
            "subject": subject,
            "status": email_status,
            "error_message": (err_msg or "")[:1000],
            "attempt_number": attempt_no,
            "idempotency_key": idem_key,
            "sent_by": actor_email,
            "sent_at": now_iso if email_status == "sent" else None,
        }).execute()

        if email_status == "sent":
            self.client.table("generated_certificates").update({
                "status": "sent",
                "sent_at": now_iso,
                "sent_to_email": recipient,
                "updated_at": now_iso,
            }).eq("id", cert["id"]).execute()
            self.client.table("offboarding_requests").update({
                "status": "certificate_sent",
                "updated_at": now_iso,
            }).eq("id", offboarding_id).execute()
        else:
            self.notify(
                offboarding_id,
                target_role="hr",
                title=f"Certificate email issue: {req.get('full_name')}",
                message=err_msg or "Email could not be delivered.",
                category="error",
            )

        self.log_audit(
            offboarding_id,
            actor_email=actor_email,
            actor_role=actor_role,
            action="send_certificate_email",
            from_status=str(req.get("status") or ""),
            to_status="certificate_sent" if email_status == "sent" else str(req.get("status") or ""),
            details={"recipient": recipient, "email_status": email_status, "error": err_msg},
        )
        return email_status, err_msg

    def complete_offboarding(
        self, offboarding_id: str, *, actor_email: str, actor_role: str
    ) -> dict[str, Any]:
        """Finalize offboarding ONLY when all mandatory clearances are complete."""
        detail = self.get_detail(offboarding_id)
        if not detail:
            raise CMSValidationError("Offboarding request not found.")
        req = detail["request"]
        mandatory_pending = [
            i for i in detail["checklists"]
            if i.get("is_mandatory") and i.get("status") not in {"completed", "na"}
        ]
        if mandatory_pending:
            names = ", ".join(i.get("title", "") for i in mandatory_pending[:3])
            raise CMSValidationError(
                f"Cannot complete offboarding while {len(mandatory_pending)} mandatory clearance task(s) remain pending ({names})."
            )
        if not detail["checklists"]:
            raise CMSValidationError("Offboarding must be approved and clearances completed before finishing.")

        now_iso = _now_iso()
        prev_status = str(req.get("status") or "")
        res = self.client.table("offboarding_requests").update({
            "status": "completed",
            "completed_by": actor_email,
            "completed_at": now_iso,
            "updated_at": now_iso,
        }).eq("id", offboarding_id).execute()

        # Preserve historical intern record and transition status -> former_intern (never delete!)
        if req.get("candidate_id"):
            self.client.table("onboarding_candidates").update({
                "status": "former_intern",
                "offboarded_at": now_iso,
                "updated_at": now_iso,
            }).eq("id", req["candidate_id"]).execute()

        self.client.table("offboarding_approvals").insert({
            "offboarding_id": offboarding_id,
            "action": "completed",
            "actor_email": actor_email,
            "actor_role": actor_role,
            "feedback": "Offboarding completed; intern transitioned to Former Intern.",
        }).execute()
        self.notify(
            offboarding_id,
            target_role="both",
            title=f"Offboarding completed: {req.get('full_name')}",
            message="Intern status updated to Former Intern. All records and certificate remain archived.",
            category="success",
        )
        self.log_audit(
            offboarding_id,
            actor_email=actor_email,
            actor_role=actor_role,
            action="complete_offboarding",
            from_status=prev_status,
            to_status="completed",
        )
        return (res.data or [req])[0]
