"""Master offboarding document templates for F13 Technologies.

Covers the 4 official offboarding documents:
1. Employee Exit Checklist & Undertaking
2. Post Association Non-Disclosure Declaration
3. Post Submission Data Destruction Declaration
4. Full and Final Settlement
"""

from __future__ import annotations

from typing import Any

EXIT_CHECKLIST_ITEMS: list[str] = [
    "SUBMITTED THE OPERATIONS MANUAL / KNOWLEDGE TRANSFER MANUAL",
    "SUBMITTED THE SUGGESTIONS / FEEDBACK FORM",
    "SUBMITTED THE REPORT OR CONCLUSION DOCUMENT",
    "RECEIVED EVALUATION SHEET (IF APPLICABLE) SIGNED BY THE REPORTING MANAGER",
    "SUBMITTED ALL THE DATA OVER CLOUD / SEND-SPACE",
    "SUBMITTED ID CARD, VISITING CARD, ANY & ALL COMPANY OWNED DEVICES (IF APPLICABLE)",
    "REMOVED ALL THE DATA FROM PERSONAL STORAGE / CLOUD STORAGE",
    "LOGGED OUT ALL ONLINE TOOLS / PLATFORMS RELATED TO THE COMPANY",
    "SIGNED POST ASSOCIATION NON-DISCLOSURE DECLARATION",
    "SIGNED POST SUBMISSION DATA DESTRUCTION DECLARATION",
    "SIGNED FULL AND FINAL SETTLEMENT",
    "OBTAINED THE CONCERNED AUTHORITY'S SIGNATURE ON THE REPORT",
]

OFFBOARDING_DOC_TEMPLATES: list[dict[str, str]] = [
    {
        "key": "offboarding_kit",
        "title": "Offboarding Documents (Exit Checklist, Post-NDA, Data Destruction & F&F)",
        "short_title": "Offboarding PDF",
        "description": "Complete 4-page offboarding PDF: Exit Checklist, Post-NDA, Data Destruction & Full and Final Settlement.",
        "default_body": """FXIII ENHANCE PVT LTD (F13 TECHNOLOGIES)
Regd. Add: 47, Rao Harnath Marg, Kapashera, New Delhi - 110037
Website: www.f13.tech | Email: info@f13.tech

EMPLOYEE EXIT CHECKLIST & UNDERTAKING

Intern Name: {{INTERN_NAME}}
Role / Position: {{ROLE}}
Association Period: {{JOINING_DATE}} to {{LAST_WORKING_DAY}}

I confirm completion of the following exit & handover mandates:
[x] 1. SUBMITTED THE OPERATIONS MANUAL / KNOWLEDGE TRANSFER MANUAL
[x] 2. SUBMITTED THE SUGGESTIONS / FEEDBACK FORM
[x] 3. SUBMITTED THE REPORT OR CONCLUSION DOCUMENT
[x] 4. RECEIVED EVALUATION SHEET (IF APPLICABLE) SIGNED BY THE REPORTING MANAGER
[x] 5. SUBMITTED ALL THE DATA OVER CLOUD / SEND-SPACE
[x] 6. SUBMITTED ID CARD, VISITING CARD, ANY & ALL COMPANY OWNED DEVICES (IF APPLICABLE)
[x] 7. REMOVED ALL THE DATA FROM PERSONAL STORAGE / CLOUD STORAGE
[x] 8. LOGGED OUT ALL ONLINE TOOLS / PLATFORMS RELATED TO THE COMPANY
[x] 9. SIGNED POST ASSOCIATION NON-DISCLOSURE DECLARATION
[x] 10. SIGNED POST SUBMISSION DATA DESTRUCTION DECLARATION
[x] 11. SIGNED FULL AND FINAL SETTLEMENT
[x] 12. OBTAINED THE CONCERNED AUTHORITY'S SIGNATURE ON THE REPORT

Kindly note that the company will only be issuing certificates and other related documents upon the successful completion of the above-mentioned points.

========================================================================

POST ASSOCIATION NON DISCLOSURE DECLARATION

I, {{INTERN_NAME}}, S/D/o {{PARENT_NAME}}, acted as {{ROLE}} from {{JOINING_DATE}} till {{LAST_WORKING_DAY}}, hereby declare that I have completed all applicable mandates as stated in the Off-boarding Mandates Checklist shared by the Company.

I hereby declare that I will, under no circumstances, share any "Confidential information" confided in me by the company with anybody or anywhere without consent. The term "Confidential Information" as used in this document shall mean any data, information, or knowledge disclosed by the Company to the Employee/Intern and not generally known to the public, including but not limited to:

a. The Company's business or operational plans or activities, existing or contemplated markets, advertising initiatives, methods of operation, products, or services;
b. The Company's suppliers or logistics data;
c. The Company's customer or supplier lists, cost of goods or services, profits and losses, budgeting, past or future sales, or financial information;
d. The Company's schematics, designs, software source or object code, compressed or uncompressed binaries, inventions, patents or patent applications or illustrations;
e. The Company's existing or contemplated designs, models or platforms, formulas, research, notes, or analytical data;
f. The Company's management, board of directors, affiliates, suppliers, customers, employees, or third-party contractors;
g. The Company's history, entity structure, accounts, or goodwill; the Company's copyrights, trademarks, trade secrets, patents, trade names, moral rights, or any other tangible or intangible rights, whether registered or unregistered;
h. The Company's technical systems, processes, methods, algorithms, computational schemas, know-how, or trade secrets;
i. The Company's employees, salaries, job related functions, duties or responsibilities; the Company's written, auditory or electronic communications;
j. Any information that if disclosed, whether true or untrue, could harm the goodwill or reputation of the Company or the Company's management, board of directors, affiliates, suppliers, customers, employees, third-party contractors, methods of operation, products, or services; or
k. Any other information of any of whatever kind and nature that the Company desires to maintain confidential.

========================================================================

POST SUBMISSION DATA DESTRUCTION DECLARATION

I, {{INTERN_NAME}}, of {{ADDRESS}}, was associated as an {{ROLE}} from {{JOINING_DATE}} till {{LAST_WORKING_DAY}}, hereby confirm that I have:

1. Destroyed all Confidential Information and all documents and materials in all non-electronic media containing Confidential Information governed by the Declaration and Undertaking signed by me in the above-referenced proceeding, including notes, memoranda, transcripts and written submissions.
2. Expunged all Confidential Information and all documents and materials in electronic media containing Confidential Information governed by the Declaration and Undertaking signed by me in the above-referenced proceeding, including notes, memoranda, transcripts and written submissions, from all electronic apparatus and data storage media under my direction or control.
3. Additionally, I hereby declare that I have handed over all the data (electronic and non-electronic) which includes but is not limited to company's finances, designs, ideas, clients, suppliers, beneficiaries, blueprints, prototype, hypothesis, reports related to the company to concerned authorities.

Dated on: {{SIGNED_DATE}}

========================================================================

FULL AND FINAL SETTLEMENT

I, {{INTERN_NAME}}, of {{ADDRESS}}, was associated as an {{ROLE}}. The association was from {{JOINING_DATE}} till {{LAST_WORKING_DAY}} and my association was {{PAID_UNPAID}} and company is not liable to pay any amount towards the Full and Final Settlement or any professional charges and/or other claim in relation with my contract with FXIII ENHANCE PRIVATE LIMITED.

There are no dues to me from FXIII ENHANCE PRIVATE LIMITED ("Company") and hence will not have any claim in the future. I discharge the Company from, all and any past, present and future disputes, controversies, actions, causes of action, claims, obligations, demands, rights, damages, costs, expenses, compensation or liabilities of any kind or nature whatsoever.

Name: {{INTERN_NAME}}
Contact No.: {{CONTACT_NO}}
Date of Birth: {{DOB}}""",
    },
]

OFFBOARDING_DOC_MAP: dict[str, dict[str, str]] = {
    doc["key"]: doc for doc in OFFBOARDING_DOC_TEMPLATES
}


def render_offboarding_doc_body(template_body: str, values: dict[str, str]) -> str:
    """Replace placeholders in an offboarding document template."""
    rendered = template_body or ""
    replacements = {
        "{{INTERN_NAME}}": values.get("full_name") or "________________________",
        "{{PARENT_NAME}}": values.get("parent_name") or "________________________",
        "{{ROLE}}": values.get("position") or "Intern",
        "{{JOINING_DATE}}": values.get("joining_date") or "____________",
        "{{LAST_WORKING_DAY}}": values.get("last_working_day") or "____________",
        "{{ADDRESS}}": values.get("address") or "________________________________________",
        "{{CONTACT_NO}}": values.get("phone") or "____________",
        "{{DOB}}": values.get("dob") or "____________",
        "{{PAID_UNPAID}}": values.get("paid_unpaid") or "unpaid",
        "{{SIGNED_DATE}}": values.get("signed_date") or "____________",
    }
    for placeholder, val in replacements.items():
        rendered = rendered.replace(placeholder, val)
    return rendered


def build_offboarding_documents(profile: dict[str, Any]) -> dict[str, Any]:
    """Build the 4 offboarding documents dictionary for a candidate/request."""
    itype = str(profile.get("internship_type") or "").strip().lower()
    paid_unpaid = "paid" if itype == "paid" else "unpaid"
    values = {
        "full_name": str(profile.get("full_name") or "").strip(),
        "parent_name": str(profile.get("parent_name") or "").strip(),
        "position": str(profile.get("position") or "Intern").strip(),
        "joining_date": str(profile.get("joining_date") or "").strip(),
        "last_working_day": str(profile.get("last_working_day") or "").strip(),
        "address": str(profile.get("address") or "").strip(),
        "phone": str(profile.get("phone") or "").strip(),
        "dob": str(profile.get("dob") or "").strip(),
        "paid_unpaid": paid_unpaid,
        "signed_date": str(profile.get("signed_date") or "").strip(),
    }
    items: dict[str, dict[str, Any]] = {}
    for tmpl in OFFBOARDING_DOC_TEMPLATES:
        items[tmpl["key"]] = {
            "key": tmpl["key"],
            "title": tmpl["title"],
            "short_title": tmpl["short_title"],
            "description": tmpl["description"],
            "body": render_offboarding_doc_body(tmpl["default_body"], values),
        }
    return {
        "items": items,
        "signatures": {},
        "checklist_confirmed": list(range(len(EXIT_CHECKLIST_ITEMS))),
        "details": values,
    }
