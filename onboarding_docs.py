"""Master onboarding document templates for F13 Technologies (FXIII Enhance Pvt Ltd).

IMPORTANT: These templates are read-only master defaults. When HR edits a
document inside the Onboarding form, ONLY that intern's sending copy is saved
inside `onboarding_candidates.documents_json`. The master templates here are
never modified.
"""

from __future__ import annotations

from datetime import date
from typing import Any


ONBOARDING_DOC_TEMPLATES: list[dict[str, str]] = [
    {
        "key": "offer_letter",
        "title": "Offer Letter",
        "short_title": "Offer Letter",
        "description": "Internship offer details, role, duration, type, and joining date.",
        "default_body": (
            "FXIII ENHANCE PRIVATE LIMITED (F13 Technologies)\n"
            "Regd. Add: 47, Rao Harnath Marg, Kapashera, New Delhi - 110037\n"
            "Website: www.f13.tech | Email: info@f13.tech\n"
            "Date: {date}\n\n"
            "STRICTLY PRIVATE AND CONFIDENTIAL\n\n"
            "Dear {intern_name},\n"
            "New Delhi, India\n\n"
            "Based on our recent discussion with you, we are pleased to extend an offer "
            "for the internship below:\n\n"
            "Role: AWS Cloud Intern\n"
            "Internship Duration: 3 Months\n"
            "Internship Type: Virtual / WFH / In office\n"
            "Joining Date: [Enter Joining Date]\n\n"
            "Please review the enclosed onboarding documents:\n"
            "- Terms of Internship\n"
            "- Notice & Annexure-I (Code of Conduct)\n"
            "- Intern Non-Disclosure and Confidentiality Agreement (NDA)\n"
            "- Documents to be Submitted by You (Checklist)\n\n"
            "This offer is subject to background/reference verification and timely "
            "submission of signed onboarding documents.\n\n"
            "Please sign and return a copy of this offer letter to confirm acceptance.\n\n"
            "Authorised Signatory\n"
            "FXIII ENHANCE PVT LTD"
        ),
    },
    {
        "key": "terms",
        "title": "Terms of Internship",
        "short_title": "Terms",
        "description": "Internship rules covering duties, hours, location, stipend, leave, and termination.",
        "default_body": (
            "TERMS OF INTERNSHIP\n"
            "FXIII ENHANCE PRIVATE LIMITED (\"F13\")\n\n"
            "Intern Name: {intern_name}\n"
            "Effective Date: {date}\n\n"
            "1. Employee Screening: Internship is subject to accuracy of submitted records "
            "and background/reference checks.\n"
            "2. Duties: Roles and responsibilities are assigned by F13 and may be updated "
            "with notice.\n"
            "3. Hours of Work: Standard working days are Monday to Saturday; extended hours "
            "or client-site timings may apply when notified.\n"
            "4. Place of Internship: Currently New Delhi, India (or remote/assigned location).\n"
            "5. Compensation & Benefits (if applicable): Stipend/compensation is processed "
            "monthly per company policy (payout on the 7th of each month after eligibility).\n"
            "6. Leave Policy: Up to 2 paid leaves per calendar month as per company policy.\n"
            "7. Termination & Notice: Either party may end the internship per applicable "
            "notice/probation rules (7 days written notice post-probation).\n"
            "8. Return of Property & Confidentiality: Return all F13 assets, data, and work "
            "product upon exit and maintain confidentiality.\n"
            "9. Communication: Official notices will be sent via email or registered address.\n"
            "10. Governing Terms: Read together with the Offer Letter and NDA under Indian law.\n\n"
            "I have read and agreed to these Terms of Internship.\n"
            "Candidate's Signature: ______________________   Date: ____________"
        ),
    },
    {
        "key": "nda",
        "title": "Intern Non-Disclosure Agreement (NDA)",
        "short_title": "NDA",
        "description": "Confidentiality agreement protecting company and client information.",
        "default_body": (
            "INTERN NON-DISCLOSURE AND CONFIDENTIALITY AGREEMENT\n\n"
            "Effective Date: {date}\n"
            "Between: FXIII ENHANCE PRIVATE LIMITED (\"Company\")\n"
            "And: {intern_name} (\"Intern\")\n"
            "Role: [Enter Intern Title]\n\n"
            "1. Confidential Information: Covers non-public business plans, client/supplier "
            "lists, financials, source code, designs, internal processes, salaries, and "
            "proprietary company data.\n"
            "2. Exclusions: Does not apply to publicly known information, prior independent "
            "work, or disclosures approved in writing / legally compelled.\n"
            "3. Confidentiality Obligations: Intern must protect all Confidential Information, "
            "use it strictly for assigned duties, and avoid unauthorized sharing.\n"
            "4. Return of Materials: All confidential files, notes, and digital records must "
            "be returned within three (3) business days of request or exit.\n"
            "5. Survival: Confidentiality obligations continue after the internship ends.\n"
            "6. Remedies: Unauthorized disclosure may entitle the Company to injunctive and "
            "legal remedies.\n"
            "7. Jurisdiction: Governed by the laws of India, courts of New Delhi.\n\n"
            "INTERN\n"
            "Name: {intern_name}\n"
            "Signature: ______________________   Date: ____________\n\n"
            "COMPANY\n"
            "FXIII ENHANCE PRIVATE LIMITED\n"
            "Authorised Signatory: ______________________"
        ),
    },
    {
        "key": "notice",
        "title": "Notice & Annexure-I (Code of Conduct)",
        "short_title": "Notice / Code",
        "description": "Workplace communication notice, code of conduct, and ethical guidelines.",
        "default_body": (
            "NOTICE — COMPANY POLICIES & CODE OF CONDUCT\n"
            "FXIII ENHANCE PRIVATE LIMITED (F13 Technologies)\n"
            "Date: {date}\n\n"
            "Dear {intern_name},\n\n"
            "Please review and follow these key workplace communication guidelines:\n"
            "1. Use official email as the primary mode of communication; calls only on "
            "weekdays during business hours for urgent matters.\n"
            "2. Avoid non-urgent communication on weekends.\n"
            "3. Do not use unofficial messaging apps/groups for company discussions.\n"
            "4. Project and role details are shared on a Need-to-Know basis.\n"
            "5. Maintain a professional, respectful tone in all communications.\n"
            "6. Do not share confidential information with any third party outside NDA terms.\n"
            "7. Expect email responses within 24 working hours.\n\n"
            "ANNEXURE-I: CODE OF CONDUCT SUMMARY\n"
            "- Protect confidential/need-to-know data and avoid sharing internal photos/details.\n"
            "- Avoid conflicts of interest; disclose potential conflicts promptly to HR.\n"
            "- Communicate truthfully, listen actively, avoid negative tone, and respect privacy.\n"
            "- Keep the workplace safe, inclusive, and focused on assigned work.\n\n"
            "Authorised Signatory: FXIII ENHANCE PVT LTD\n"
            "Candidate's Signature: ______________________   Date: ____________"
        ),
    },
    {
        "key": "checklist",
        "title": "Documents to be Submitted by You",
        "short_title": "Doc Checklist",
        "description": "Onboarding document submission checklist for the intern.",
        "default_body": (
            "DOCUMENTS TO BE SUBMITTED BY YOU\n"
            "Candidate: {intern_name}\n"
            "Date: {date}\n\n"
            "[ ] Acceptance of Internship/Job Offer (via email)\n"
            "[ ] Signed Non-Disclosure Agreement (NDA)\n"
            "[ ] Signed Offer Letter & Terms of Internship\n"
            "[ ] Signed Notice & Code of Conduct\n"
            "[ ] Educational Qualification Certificates (copy / original for verification)\n"
            "[ ] Updated Resume\n"
            "[ ] Copy of Aadhaar / UIDAI\n"
            "[ ] Copy of PAN Card\n"
            "[ ] 3 Passport Size Photographs\n"
            "[ ] Last 3 Months Salary Slip (if applicable)\n"
            "[ ] Experience / Previous Internship Letter (if applicable)\n"
            "[ ] Relieving Letter from previous organisation (if applicable)\n"
            "[ ] Letter of Recommendation / Certifications (if any)\n"
            "[ ] Medical Fitness Details (allergies/treatments, if any)\n"
            "[ ] Permanent and Temporary Address Proof\n"
            "[ ] Banking Details (Cancelled Cheque)\n"
            "[ ] PF Account Details (if applicable)\n"
            "[ ] Copy of Driving License (if applicable)\n"
            "[ ] Provisional Degree & Mark Sheets / X & XII Certificates\n"
            "[ ] Institution Identity Card Copy\n"
            "[ ] Emergency Contact Details\n"
            "[ ] Police Verification (if requested)\n\n"
            "*Please send all applicable documents along with emergency contact details."
        ),
    },
]

ONBOARDING_DOC_MAP: dict[str, dict[str, str]] = {
    doc["key"]: doc for doc in ONBOARDING_DOC_TEMPLATES
}

JOINING_POSTER_URL = "/static/img/f13-joining-poster.jpg"


def render_master_doc(key: str, intern_name: str = "", today_str: str = "") -> str:
    """Return a fresh sending-copy draft from the read-only master template."""
    tmpl = ONBOARDING_DOC_MAP.get(key)
    if not tmpl:
        return ""
    name_val = (intern_name or "").strip() or "[Intern Name]"
    date_val = today_str or date.today().strftime("%d %B, %Y")
    return tmpl["default_body"].format(intern_name=name_val, date=date_val)


def get_master_templates_for_ui() -> list[dict[str, str]]:
    """Return read-only master templates with placeholders ready for JS rendering."""
    today_val = date.today().strftime("%d %B, %Y")
    return [
        {
            "key": t["key"],
            "title": t["title"],
            "short_title": t["short_title"],
            "description": t["description"],
            "default_body": t["default_body"].replace("{date}", today_val),
        }
        for t in ONBOARDING_DOC_TEMPLATES
    ]


def build_sending_documents(
    *,
    selected_keys: list[str],
    edited_bodies: dict[str, str],
    intern_name: str,
    include_poster: bool = True,
) -> dict[str, Any]:
    """Build per-intern sending copy dict without ever modifying master templates."""
    today_val = date.today().strftime("%d %B, %Y")
    docs: dict[str, dict[str, Any]] = {}
    for tmpl in ONBOARDING_DOC_TEMPLATES:
        key = tmpl["key"]
        if key not in selected_keys:
            continue
        master_text = render_master_doc(key, intern_name=intern_name, today_str=today_val)
        raw_edit = (edited_bodies.get(key) or "").strip()
        final_body = raw_edit if raw_edit else master_text
        is_edited = bool(raw_edit and raw_edit != master_text.strip())
        docs[key] = {
            "key": key,
            "title": tmpl["title"],
            "short_title": tmpl["short_title"],
            "body": final_body,
            "edited": is_edited,
        }
    return {
        "include_poster": bool(include_poster),
        "poster_url": JOINING_POSTER_URL if include_poster else "",
        "items": docs,
    }
