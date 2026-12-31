from __future__ import annotations

from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
from pypdf import PdfReader
from io import BytesIO

import app as cms_app
from db import AuthSession, normalize_permissions
from offboarding_certificate import build_completion_certificate


class OffboardingRepository:
    def __init__(self) -> None:
        self.candidate = {
            "id": "candidate-1",
            "full_name": "Asha Mehta",
            "email": "asha@example.test",
            "status": "active",
            "intern_info": (
                "Phone: +91 90000 00001\nIntern Type: Paid\n"
                "Role / Team: Product Design Intern · UX Team\n"
                "Mentor / Manager: Riya Sharma\nJoining Date: 2026-09-01"
            ),
        }
        self.request: dict[str, Any] | None = None
        self.checklists: list[dict[str, Any]] = []
        self.approvals: list[dict[str, Any]] = []
        self.audits: list[dict[str, Any]] = []
        self.certificate: dict[str, Any] | None = None
        self.versions: list[dict[str, Any]] = []
        self.email_logs: list[dict[str, Any]] = []
        self.file_bytes = b"certificate-pdf"

    def list_onboarding_candidates(self) -> list[dict[str, Any]]:
        return [self.candidate]

    def get_onboarding_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        return self.candidate if candidate_id == self.candidate["id"] else None

    def list_offboarding_requests(self) -> list[dict[str, Any]]:
        if not self.request:
            return []
        return [{**self.request, "certificate": self.certificate, "clearances": []}]

    def list_users(self) -> list[dict[str, Any]]:
        return []

    def create_offboarding_request(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.request = {"id": "off-1", **payload}
        return self.request

    def get_offboarding_request(self, request_id: str) -> dict[str, Any] | None:
        return self.request if self.request and request_id == self.request["id"] else None

    def update_offboarding_request(self, request_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        assert self.request and request_id == self.request["id"]
        self.request.update(payload)
        return self.request

    def add_offboarding_approval(self, request_id: str, action: str, actor_email: str, comments: str = "") -> dict[str, Any]:
        item = {"request_id": request_id, "action": action, "actor_email": actor_email, "comments": comments}
        self.approvals.append(item)
        return item

    def add_offboarding_audit(self, request_id: str, actor_email: str, action: str, details: dict[str, Any] | None = None) -> None:
        self.audits.append({"request_id": request_id, "actor_email": actor_email, "action": action, "details": details or {}})

    def start_offboarding_clearance(self, request_id: str, tasks: list[dict[str, Any]]) -> None:
        self.checklists = [{"id": f"task-{n}", "request_id": request_id, **task, "status": "pending"} for n, task in enumerate(tasks)]

    def list_offboarding_checklists(self, request_id: str) -> list[dict[str, Any]]:
        return self.checklists

    def update_offboarding_checklist(self, item_id: str, *, status: str, assigned_to: str, comments: str, completed_by: str) -> dict[str, Any]:
        item = next(row for row in self.checklists if row["id"] == item_id)
        item.update({"status": status, "assigned_to": assigned_to, "comments": comments, "completed_by": completed_by if status == "complete" else ""})
        return item

    def get_offboarding_bundle(self, request_id: str) -> dict[str, Any] | None:
        if not self.request or request_id != self.request["id"]:
            return None
        return {
            **self.request,
            "checklists": self.checklists,
            "clearances": [],
            "approvals": self.approvals,
            "audit_logs": self.audits,
            "exit_interview": None,
            "certificate": self.certificate,
            "certificate_versions": self.versions,
            "email_logs": self.email_logs,
        }

    def upload_offboarding_certificate(self, path: str, content: bytes) -> None:
        self.file_bytes = content

    def create_offboarding_certificate(self, request_id: str, reference_id: str, storage_path: str, data_snapshot: dict[str, Any], actor_email: str) -> dict[str, Any]:
        self.certificate = {"id": "cert-1", "request_id": request_id, "reference_id": reference_id, "current_version": 1, "status": "awaiting_hr_review", "delivery_status": "not_sent"}
        version = {"id": "ver-1", "certificate_id": "cert-1", "version_number": 1, "storage_path": storage_path, "data_snapshot": data_snapshot}
        self.versions.append(version)
        self.request["status"] = "certificate_awaiting_review"
        return {"certificate": self.certificate, "version": version}

    def add_certificate_version(self, certificate_id: str, version_number: int, storage_path: str, data_snapshot: dict[str, Any], actor_email: str, correction_note: str) -> dict[str, Any]:
        version = {"id": f"ver-{version_number}", "certificate_id": certificate_id, "version_number": version_number, "storage_path": storage_path, "data_snapshot": data_snapshot, "correction_note": correction_note}
        self.versions.append(version)
        self.certificate.update({"current_version": version_number, "status": "awaiting_hr_review", "delivery_status": "not_sent"})
        return version

    def update_offboarding_certificate(self, certificate_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        assert self.certificate and certificate_id == self.certificate["id"]
        self.certificate.update(payload)
        return self.certificate

    def claim_certificate_email_send(self, certificate_id: str) -> bool:
        if not self.certificate or self.certificate["status"] != "approved" or self.certificate["delivery_status"] not in {"not_sent", "failed"}:
            return False
        self.certificate["delivery_status"] = "sending"
        return True

    def download_offboarding_certificate(self, path: str) -> bytes:
        return self.file_bytes

    def mark_offboarding_certificate_sent(self, request_id: str, certificate_id: str, sent_at: str) -> None:
        self.certificate.update({"status": "sent", "delivery_status": "sent", "sent_at": sent_at})
        self.request["status"] = "certificate_sent"

    def add_offboarding_email_log(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.email_logs.append(payload)
        return payload

    def complete_offboarding(self, request_id: str, completed_by: str) -> None:
        assert self.request["status"] == "certificate_sent"
        assert all(item["status"] == "complete" for item in self.checklists)
        self.request["status"] = "completed"
        self.candidate["status"] = "former"


def test_offboarding_end_to_end_mocked_supabase() -> None:
    repo = OffboardingRepository()
    role = {"value": "hr"}
    session = AuthSession("token", "refresh", "user-1", "hr@example.test", 9999999999)

    def resolve_auth(_request: Any) -> tuple[AuthSession, OffboardingRepository, bool]:
        return session, repo, False

    def get_access(_session: Any, _repo: Any) -> tuple[str, dict[str, bool], bool]:
        return role["value"], normalize_permissions(role["value"]), True

    with patch.object(cms_app, "_resolve_auth", side_effect=resolve_auth), \
         patch.object(cms_app, "_get_access", side_effect=get_access), \
         patch.object(cms_app, "_load_sidebar_categories", return_value=[]), \
         patch.object(cms_app, "_notify_offboarding_email", return_value=(True, "")), \
         patch.object(cms_app, "build_completion_certificate", return_value=b"%PDF-1.4 certificate"):
        client = TestClient(cms_app.app, follow_redirects=False)

        page = client.get("/offboarding")
        assert page.status_code == 200
        assert "Start Offboarding" in page.text
        assert "Asha Mehta" in page.text
        selected_page = client.get("/offboarding?candidate_id=candidate-1")
        assert selected_page.status_code == 200
        assert 'value="candidate-1"' in selected_page.text
        assert 'selected>' in selected_page.text

        created = client.post("/offboarding/create", data={
            "candidate_id": "candidate-1", "last_working_day": "2026-12-31",
            "reason": "Internship completed", "position": "Product Design Intern",
            "department": "UX Team", "manager": "Riya Sharma", "joining_date": "2026-09-01",
            "submit_mode": "submit",
        })
        assert created.status_code == 303
        assert repo.request["status"] == "pending_admin"
        existing_process = client.get("/offboarding?candidate_id=candidate-1")
        assert existing_process.status_code == 303
        assert existing_process.headers["location"] == "/offboarding/off-1"

        role["value"] = "admin"
        returned = client.post("/offboarding/off-1/reject", data={"feedback": "Confirm final working date"})
        assert returned.status_code == 303
        assert repo.request["status"] == "needs_hr_revision"
        assert repo.request["admin_feedback"] == "Confirm final working date"

        role["value"] = "hr"
        resubmitted = client.post("/offboarding/off-1/update", data={
            "last_working_day": "2026-12-31", "reason": "Internship completed",
            "position": "Product Design Intern", "department": "UX Team",
            "manager": "Riya Sharma", "joining_date": "2026-09-01", "submit_mode": "submit",
        })
        assert resubmitted.status_code == 303
        assert repo.request["status"] == "pending_admin"

        role["value"] = "admin"
        approved = client.post("/offboarding/off-1/approve", data={"comments": "Approved"})
        assert approved.status_code == 303
        assert repo.request["status"] == "clearance_in_progress"
        assert len(repo.checklists) == len(cms_app.OFFBOARDING_CHECKLIST)
        detail_page = client.get("/offboarding/off-1")
        assert detail_page.status_code == 200
        assert "Clearance checklist" in detail_page.text

        role["value"] = "hr"
        for task in repo.checklists:
            response = client.post(f"/offboarding/off-1/checklist/{task['id']}", data={
                "status": "complete", "assigned_to": "HR / Department", "comments": "Cleared",
            })
            assert response.status_code == 303
        assert repo.request["status"] == "final_verification"

        role["value"] = "admin"
        generated = client.post("/offboarding/off-1/generate-certificate")
        assert generated.status_code == 303
        assert repo.certificate["status"] == "awaiting_hr_review"
        certificate_page = client.get("/offboarding/off-1")
        assert certificate_page.status_code == 200
        assert "Completion certificate" in certificate_page.text

        role["value"] = "hr"
        correction = client.post("/offboarding/off-1/certificate/correction", data={
            "position": "AWS Cloud Intern", "department": "Cloud", "joining_date": "2026-09-01",
            "last_working_day": "2026-12-31", "comments": "Update certificate department and role",
        })
        assert correction.status_code == 303
        assert repo.certificate["status"] == "correction_requested"

        role["value"] = "admin"
        regenerated = client.post("/offboarding/off-1/generate-certificate")
        assert regenerated.status_code == 303
        assert repo.certificate["current_version"] == 2
        preview = client.get("/offboarding/off-1/certificate/2/preview")
        assert preview.status_code == 200
        assert preview.headers["content-type"] == "application/pdf"

        role["value"] = "hr"
        certificate_approved = client.post("/offboarding/off-1/certificate/approve")
        assert certificate_approved.status_code == 303
        assert repo.certificate["status"] == "approved"

        from types import SimpleNamespace
        with patch.object(cms_app, "settings", SimpleNamespace(
            has_smtp=True, smtp_host="smtp.example.test", smtp_port=587,
            smtp_user="hr@example.test", smtp_pass="secret", smtp_from="hr@example.test",
            cookie_secure=False,
        )), patch.object(cms_app.smtplib, "SMTP", _FailSMTP):
            failed = client.post("/offboarding/off-1/certificate/send")
        assert failed.status_code == 303
        assert repo.certificate["delivery_status"] == "failed"

        with patch.object(cms_app, "settings", SimpleNamespace(
            has_smtp=True, smtp_host="smtp.example.test", smtp_port=587,
            smtp_user="hr@example.test", smtp_pass="secret", smtp_from="hr@example.test",
            cookie_secure=False,
        )), patch.object(cms_app.smtplib, "SMTP", _FakeSMTP):
            sent = client.post("/offboarding/off-1/certificate/send")
        assert sent.status_code == 303
        assert repo.certificate["delivery_status"] == "sent"
        assert repo.request["status"] == "certificate_sent"
        sent_logs = len(repo.email_logs)
        duplicate = client.post("/offboarding/off-1/certificate/send")
        assert duplicate.status_code == 303
        assert len(repo.email_logs) == sent_logs

        completed = client.post("/offboarding/off-1/complete")
        assert completed.status_code == 303
        assert repo.request["status"] == "completed"
        assert repo.candidate["status"] == "former"


class _FakeSMTP:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def __enter__(self) -> "_FakeSMTP":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def starttls(self) -> None:
        return None

    def login(self, *_args: Any) -> None:
        return None

    def send_message(self, _message: Any) -> None:
        return None


class _FailSMTP(_FakeSMTP):
    def send_message(self, _message: Any) -> None:
        raise RuntimeError("Temporary SMTP failure")


def test_certificate_pdf_contains_dynamic_data_without_sample_intern_claims() -> None:
    pdf_bytes = build_completion_certificate({
        "intern_name": "Sample Intern", "position": "AWS Cloud Intern", "department": "Cloud",
        "start_date": "2026-09-01", "completion_date": "2026-12-08",
        "reference_id": "F13-INT-2026-TEST1234", "issue_date": "2026-12-31",
        "signatory_name": "Kartik Kharbanda", "signatory_title": "Co-founder & Director",
    })
    page_text = PdfReader(BytesIO(pdf_bytes)).pages[0].extract_text() or ""
    assert "Sample Intern" in page_text
    assert "AWS Cloud Intern" in page_text
    assert "Cloud" in page_text
    assert "F13-INT-2026-TEST1234" in page_text
    assert "01 Sep 2026" in page_text and "08 Dec 2026" in page_text
    assert "admirable work ethic" not in page_text

