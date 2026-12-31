"""End-to-end tests for F13CMS Offboarding Portal, Certificate PDF & QR Validator."""

from __future__ import annotations

import time
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

import app as cms_app
import certificate_gen as cg
import offboarding_service as os_mod
from db import AuthSession, CMSValidationError, normalize_permissions


def _session(email: str) -> AuthSession:
    return AuthSession(
        access_token="tok",
        refresh_token="ref",
        user_id="uid-1",
        email=email,
        expires_at=int(time.time()) + 3600,
    )


def _auth_cookies() -> dict[str, str]:
    s = _session("hr@f13cms.dev")
    token = cms_app.serializer.dumps({"a": s.access_token, "r": s.refresh_token, "u": s.user_id, "e": s.email, "x": s.expires_at})
    return {cms_app.settings.session_cookie_name: token}


class FakeOffboardingService:
    """In-memory state machine mirroring OffboardingService for end-to-end workflow verification."""

    def __init__(self) -> None:
        self.candidates: dict[str, dict[str, Any]] = {
            "cand-payal": {
                "id": "cand-payal",
                "full_name": "Payal",
                "email": "payal@example.com",
                "status": "active",
                "intern_info": "Role / Team: AWS Cloud Intern · Cloud Engineering\nMentor / Manager: Kartik Kharbanda\nJoining Date: 2026-09-08",
                "activated_at": "2026-09-08",
            }
        }
        self.requests: dict[str, dict[str, Any]] = {}
        self.checklists: dict[str, list[dict[str, Any]]] = {}
        self.clearances: dict[str, dict[str, dict[str, Any]]] = {}
        self.approvals: dict[str, list[dict[str, Any]]] = {}
        self.exit_interviews: dict[str, dict[str, Any]] = {}
        self.certificates: dict[str, dict[str, Any]] = {}
        self.cert_versions: dict[str, list[dict[str, Any]]] = {}
        self.email_logs: dict[str, list[dict[str, Any]]] = {}
        self.audit_logs: dict[str, list[dict[str, Any]]] = {}
        self.notifications: list[dict[str, Any]] = []

    def list_requests(self, *, search="", status="", department="", last_working_day=""):
        rows = []
        for r in self.requests.values():
            copy = dict(r)
            copy["certificate"] = self.certificates.get(r["id"])
            copy["status_label"] = os_mod.STATUS_LABEL_MAP.get(r["status"], r["status"])
            copy["status_tone"] = os_mod.STATUS_TONE_MAP.get(r["status"], "info")
            if status and r["status"] != status:
                continue
            if search and search.lower() not in (r["full_name"] + r["email"]).lower():
                continue
            rows.append(copy)
        return rows

    def get_dashboard_metrics(self, rows):
        return os_mod.OffboardingService.get_dashboard_metrics(self, rows)  # type: ignore[arg-type]

    def list_eligible_interns(self):
        return [os_mod.parse_intern_info(c) for c in self.candidates.values() if c["status"] in {"active", "processing"}]

    def list_former_interns(self, search=""):
        return [os_mod.parse_intern_info(c) for c in self.candidates.values() if c["status"] == "former_intern"]

    def list_notifications(self, role, limit=20):
        return list(self.notifications)

    def mark_notification_read(self, nid, actor_email):
        for n in self.notifications:
            if n["id"] == nid:
                n["is_read"] = True

    def get_detail(self, offboarding_id):
        req = self.requests.get(offboarding_id)
        if not req:
            return None
        r = dict(req)
        r["status_label"] = os_mod.STATUS_LABEL_MAP.get(r["status"], r["status"])
        r["status_tone"] = os_mod.STATUS_TONE_MAP.get(r["status"], "info")
        r["status_index"] = os_mod.STATUS_ORDER_MAP.get(r["status"], 0)
        chk = self.checklists.get(offboarding_id, [])
        grouped = {d: [i for i in chk if i["department"] == d] for d in os_mod.DEPARTMENT_ORDER}
        return {
            "request": r,
            "candidate": self.candidates.get(r["candidate_id"]),
            "checklists": chk,
            "grouped_checklists": grouped,
            "clearances": self.clearances.get(offboarding_id, {}),
            "approvals": self.approvals.get(offboarding_id, []),
            "exit_interview": self.exit_interviews.get(offboarding_id),
            "certificate": self.certificates.get(offboarding_id),
            "certificate_versions": self.cert_versions.get(offboarding_id, []),
            "email_logs": self.email_logs.get(offboarding_id, []),
            "audit_logs": self.audit_logs.get(offboarding_id, []),
        }

    def create_request(self, *, candidate_id, last_working_day, reason, exit_remarks="", additional_comments="", handover_info="", pronoun="they", submit_action="submit", actor_email="", actor_role=""):
        cand = self.candidates.get(candidate_id)
        if not cand:
            raise CMSValidationError("Intern not found.")
        info = os_mod.parse_intern_info(cand)
        oid = "obf-1"
        row = {
            "id": oid,
            **info,
            "pronoun": pronoun,
            "last_working_day": last_working_day,
            "reason": reason,
            "exit_remarks": exit_remarks,
            "additional_comments": additional_comments,
            "handover_info": handover_info,
            "status": "pending_admin" if submit_action == "submit" else "draft",
            "admin_feedback": "",
            "submitted_by": actor_email,
        }
        self.requests[oid] = row
        self.approvals[oid] = [{"action": "submitted", "actor_email": actor_email, "feedback": reason, "created_at": "2026-12-31T00:00:00+00:00"}]
        self.audit_logs[oid] = []
        self.email_logs[oid] = []
        return row

    def update_and_resubmit(self, oid, **kw):
        row = self.requests[oid]
        row.update({
            "last_working_day": kw["last_working_day"],
            "reason": kw["reason"],
            "pronoun": kw.get("pronoun", row["pronoun"]),
            "status": "pending_admin" if kw.get("submit") else row["status"],
        })
        self.approvals[oid].append({"action": "resubmitted", "actor_email": kw["actor_email"], "feedback": kw["reason"], "created_at": "2026-12-31T00:00:00+00:00"})
        return row

    def reject_request(self, oid, *, actor_email, feedback):
        if not feedback.strip():
            raise CMSValidationError("Mandatory feedback is required.")
        self.requests[oid]["status"] = "requires_revision"
        self.requests[oid]["admin_feedback"] = feedback
        self.approvals[oid].append({"action": "rejected", "actor_email": actor_email, "feedback": feedback, "created_at": "2026-12-31T00:00:00+00:00"})
        return self.requests[oid]

    def approve_request(self, oid, *, actor_email, feedback=""):
        self.requests[oid]["status"] = "clearance_in_progress"
        self.requests[oid]["admin_feedback"] = feedback
        self.checklists[oid] = [
            {**item, "id": f"chk-{idx}", "status": "pending", "comments": "", "completed_by": "", "completed_at": None}
            for idx, item in enumerate(os_mod.DEFAULT_CHECKLIST_ITEMS)
        ]
        self.clearances[oid] = {d: {"department": d, "status": "pending"} for d in os_mod.DEPARTMENT_ORDER}
        self.approvals[oid].append({"action": "approved", "actor_email": actor_email, "feedback": feedback, "created_at": "2026-12-31T00:00:00+00:00"})
        return self.requests[oid]

    def update_checklist_item(self, oid, item_id, *, status, comments="", assigned_to="", actor_email="", actor_role=""):
        for item in self.checklists[oid]:
            if item["id"] == item_id:
                item["status"] = status
                item["comments"] = comments
                item["completed_by"] = actor_email
                item["completed_at"] = "2026-12-31T00:00:00+00:00"
        all_done = all(i["status"] in {"completed", "na"} for i in self.checklists[oid] if i["is_mandatory"])
        if all_done:
            self.requests[oid]["status"] = "certificate_generation"
            for d in os_mod.DEPARTMENT_ORDER:
                self.clearances[oid][d]["status"] = "cleared"
        return self.requests[oid]["status"]

    def save_exit_interview(self, oid, **kw):
        self.exit_interviews[oid] = {**kw, "rehire_eligible": kw.get("rehire_eligible") == "yes"}
        return self.exit_interviews[oid]

    def generate_or_regenerate_certificate(self, oid, *, base_url, actor_email, actor_role, **kw):
        req = self.requests[oid]
        existing = self.certificates.get(oid)
        ver = (existing["version_number"] + 1) if existing else 1
        cert_no = existing["cert_no"] if existing else "38aad44"
        p1, p2 = cg.default_certificate_paragraphs(
            intern_name=kw.get("intern_name") or req["full_name"],
            position=kw.get("position") or req["position"],
            department=kw.get("department") or req["department"],
            start_date=kw.get("start_date") or req["joining_date"],
            end_date=kw.get("end_date") or req["last_working_day"],
            pronoun=kw.get("pronoun") or req["pronoun"],
        )
        cert = {
            "id": "cert-1",
            "offboarding_id": oid,
            "cert_no": cert_no,
            "intern_name": kw.get("intern_name") or req["full_name"],
            "position": kw.get("position") or req["position"],
            "department": kw.get("department") or req["department"],
            "start_date": kw.get("start_date") or req["joining_date"],
            "end_date": kw.get("end_date") or req["last_working_day"],
            "duration_text": cg.compute_duration_text(req["joining_date"], req["last_working_day"]),
            "issue_date": kw.get("issue_date") or "2026-12-08",
            "pronoun": kw.get("pronoun") or req["pronoun"],
            "body_paragraph_1": kw.get("body_paragraph_1") or p1,
            "body_paragraph_2": kw.get("body_paragraph_2") or p2,
            "signatory_name": kw.get("signatory_name") or "Kartik Kharbanda",
            "signatory_title": kw.get("signatory_title") or "Co-founder & Director",
            "location": "New Delhi - IN",
            "validation_url": f"{base_url}/validate/{cert_no}",
            "storage_status": "local",
            "version_number": ver,
            "status": "awaiting_hr_review",
        }
        self.certificates[oid] = cert
        self.cert_versions.setdefault(oid, []).insert(0, {
            "version_number": ver,
            "snapshot": dict(cert),
            "change_reason": kw.get("change_reason") or "Initial",
            "created_by": actor_email,
            "created_at": "2026-12-31T00:00:00+00:00",
        })
        self.requests[oid]["status"] = "certificate_review"
        return cert

    def get_certificate_pdf_bytes(self, oid, version=None):
        c = self.certificates[oid]
        pdf = cg.generate_certificate_pdf(
            cert_no=c["cert_no"],
            intern_name=c["intern_name"],
            position=c["position"],
            department=c["department"],
            start_date=c["start_date"],
            end_date=c["end_date"],
            duration_text=c["duration_text"],
            issue_date=c["issue_date"],
            pronoun=c["pronoun"],
            body_paragraph_1=c["body_paragraph_1"],
            body_paragraph_2=c["body_paragraph_2"],
            signatory_name=c["signatory_name"],
            signatory_title=c["signatory_title"],
            location=c["location"],
            validation_url=c["validation_url"],
        )
        return pdf, f"F13_Certificate_{c['cert_no']}.pdf"

    def review_certificate(self, oid, *, decision, notes="", actor_email="", actor_role=""):
        if decision == "approve":
            self.certificates[oid]["status"] = "approved"
            self.requests[oid]["status"] = "certificate_approved"
        else:
            self.certificates[oid]["status"] = "changes_requested"
        return self.certificates[oid]

    def send_certificate_email_to_intern(self, oid, *, actor_email, actor_role, allow_retry=False):
        c = self.certificates[oid]
        if c["status"] not in {"approved", "sent"}:
            raise CMSValidationError("HR must review and approve the certificate before sending.")
        if c["status"] == "sent" and not allow_retry:
            raise CMSValidationError("Already sent.")
        c["status"] = "sent"
        self.requests[oid]["status"] = "certificate_sent"
        self.email_logs[oid].append({
            "recipient_email": self.requests[oid]["email"],
            "status": "sent",
            "attempt_number": len(self.email_logs[oid]) + 1,
            "error_message": "",
            "created_at": "2026-12-31T00:00:00+00:00",
        })
        return "sent", ""

    def complete_offboarding(self, oid, *, actor_email, actor_role):
        pending = [i for i in self.checklists.get(oid, []) if i["is_mandatory"] and i["status"] not in {"completed", "na"}]
        if pending:
            raise CMSValidationError("Mandatory tasks pending.")
        self.requests[oid]["status"] = "completed"
        self.candidates[self.requests[oid]["candidate_id"]]["status"] = "former_intern"
        return self.requests[oid]


class FakeRepo:
    def __init__(self, svc: FakeOffboardingService) -> None:
        self.offboarding_service = svc

    def list_categories(self, include_counts=False):
        return []

    def get_user_access(self, email: str):
        role = "admin" if "admin" in email else ("hr" if "hr" in email else "editor")
        return role, normalize_permissions(role), True


def test_certificate_pdf_and_qr_generation() -> None:
    pdf_bytes = cg.generate_certificate_pdf(
        cert_no="38aad44",
        intern_name="Payal",
        position="AWS Cloud Intern",
        department="Cloud Engineering",
        start_date="2026-09-08",
        end_date="2026-12-08",
        duration_text="3 Months",
        issue_date="2026-12-08",
        pronoun="she",
        validation_url="http://127.0.0.1:8081/validate/38aad44",
    )
    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 5000
    assert cg.format_cert_date("2026-12-08") == "8th Dec 2026"
    assert cg.format_cert_date("2026-05-01") == "1st May 2026"
    assert cg.compute_duration_text("2026-09-08", "2026-12-08") == "3 Months"
    p1, p2 = cg.default_certificate_paragraphs(
        intern_name="Payal",
        position="AWS Cloud Intern",
        department="Cloud Engineering",
        start_date="2026-09-08",
        end_date="2026-12-08",
        pronoun="she",
    )
    assert "Payal" in p1 and "her internship" in p1 and "Cloud Engineering" in p1 and "her future" in p2


def test_full_offboarding_workflow_end_to_end() -> None:
    svc = FakeOffboardingService()
    repo = FakeRepo(svc)
    client = TestClient(cms_app.app, follow_redirects=False)

    # 1. Unauthenticated redirect
    assert client.get("/offboarding").status_code == 303

    client.cookies.update(_auth_cookies())

    # 2. HR views dashboard & initiates offboarding for Payal
    with patch.object(cms_app, "_resolve_auth", return_value=(_session("hr@f13cms.dev"), repo, False)):
        r = client.get("/offboarding")
        assert r.status_code == 200
        assert "Offboarding" in r.text
        assert "Payal" in r.text
        r_create = client.post(
            "/offboarding",
            data={
                "candidate_id": "cand-payal",
                "last_working_day": "2026-12-08",
                "reason": "Internship Completed",
                "pronoun": "she",
                "submit_action": "submit",
            },
        )
        assert r_create.status_code == 303
        assert r_create.headers["location"] == "/offboarding/obf-1"
        assert svc.requests["obf-1"]["status"] == "pending_admin"

    # 3. Admin rejects with mandatory feedback -> requires_revision
    with patch.object(cms_app, "_resolve_auth", return_value=(_session("admin@f13cms.dev"), repo, False)):
        r_rej = client.post("/offboarding/obf-1/reject", data={"feedback": "Confirm handover doc"})
        assert r_rej.status_code == 303
        assert svc.requests["obf-1"]["status"] == "requires_revision"

    # 4. HR resubmits -> pending_admin
    with patch.object(cms_app, "_resolve_auth", return_value=(_session("hr@f13cms.dev"), repo, False)):
        r_resub = client.post(
            "/offboarding/obf-1/update",
            data={"last_working_day": "2026-12-08", "reason": "Internship Completed", "pronoun": "she", "submit_action": "submit"},
        )
        assert r_resub.status_code == 303
        assert svc.requests["obf-1"]["status"] == "pending_admin"

    # 5. Admin approves -> clearance_in_progress + checklist seeded
    with patch.object(cms_app, "_resolve_auth", return_value=(_session("admin@f13cms.dev"), repo, False)):
        r_app = client.post("/offboarding/obf-1/approve", data={"feedback": "Approved"})
        assert r_app.status_code == 303
        assert svc.requests["obf-1"]["status"] == "clearance_in_progress"
        assert len(svc.checklists["obf-1"]) == len(os_mod.DEFAULT_CHECKLIST_ITEMS)

        # Cannot complete while mandatory checklist items remain pending
        r_early = client.post("/offboarding/obf-1/complete")
        assert r_early.status_code == 303
        assert svc.requests["obf-1"]["status"] == "clearance_in_progress"

    # 6. Complete all mandatory checklist tasks
    with patch.object(cms_app, "_resolve_auth", return_value=(_session("hr@f13cms.dev"), repo, False)):
        for item in svc.checklists["obf-1"]:
            if item["is_mandatory"]:
                client.post(f"/offboarding/obf-1/checklist/{item['id']}", data={"status": "completed", "comments": "Verified"})
        assert svc.requests["obf-1"]["status"] == "certificate_generation"

        # 7. Generate Certificate v1, Preview HTML & Download PDF
        r_gen = client.post(
            "/offboarding/obf-1/certificate/generate",
            data={"intern_name": "Payal", "position": "AWS Cloud Intern", "department": "Cloud Engineering", "pronoun": "she"},
        )
        assert r_gen.status_code == 303
        assert svc.certificates["obf-1"]["cert_no"] == "38aad44"
        assert svc.certificates["obf-1"]["version_number"] == 1

        r_prev = client.get("/offboarding/obf-1/certificate/preview")
        assert r_prev.status_code == 200
        assert "CERTIFICATE" in r_prev.text
        assert "Payal" in r_prev.text
        assert "AWS Cloud Intern" in r_prev.text
        assert "SCAN TO VALIDATE" in r_prev.text

        r_pdf = client.get("/offboarding/obf-1/certificate/pdf")
        assert r_pdf.status_code == 200
        assert r_pdf.headers["content-type"] == "application/pdf"
        assert r_pdf.content.startswith(b"%PDF")

        # 8. Cannot send before HR approves certificate
        client.post("/offboarding/obf-1/certificate/send")
        assert svc.certificates["obf-1"]["status"] == "awaiting_hr_review"

        # 9. HR approves certificate & sends email
        client.post("/offboarding/obf-1/certificate/review", data={"decision": "approve"})
        assert svc.certificates["obf-1"]["status"] == "approved"
        client.post("/offboarding/obf-1/certificate/send")
        assert svc.certificates["obf-1"]["status"] == "sent"
        assert len(svc.email_logs["obf-1"]) == 1

    # 10. Admin finalizes offboarding -> Former Intern archived
    with patch.object(cms_app, "_resolve_auth", return_value=(_session("admin@f13cms.dev"), repo, False)):
        client.post("/offboarding/obf-1/complete")
        assert svc.requests["obf-1"]["status"] == "completed"
        assert svc.candidates["cand-payal"]["status"] == "former_intern"

    # 11. Public QR validator returns safe public fields (no email!)
    fake_pub_cert = {
        "cert_no": "38aad44",
        "intern_name": "Payal",
        "position": "AWS Cloud Intern",
        "department": "Cloud Engineering",
        "start_date": "2026-09-08",
        "end_date": "2026-12-08",
        "duration_text": "3 Months",
        "issue_date": "2026-12-08",
        "signatory_name": "Kartik Kharbanda",
        "signatory_title": "Co-founder & Director",
        "location": "New Delhi - IN",
        "status": "sent",
        "version_number": 1,
    }
    with patch.object(cms_app, "_lookup_public_certificate", return_value=fake_pub_cert):
        rv = client.get("/validate/38aad44")
        assert rv.status_code == 200
        assert "Verified Authentic Certificate" in rv.text
        assert "payal@example.com" not in rv.text
        rj = client.get("/api/public/certificates/38aad44")
        assert rj.status_code == 200
        assert rj.json()["valid"] is True
        assert "email" not in rj.json()["certificate"]
