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
        "description": "Engagement offer details, role, start date, hours, work mode, compensation, leaves, and notice.",
        "default_body": (
            "FXIII ENHANCE PRIVATE LIMITED (F13 Technologies)\n"
            "Regd. Add: 47, Rao Harnath Marg, Kapashera, New Delhi-110037\n"
            "CIN: U72900DL2018PTC337917\n"
            "GSTIN: 07AADCF4775B1ZS\n"
            "Website: www.f13.tech | Email: info@f13.tech\n"
            "Date: {date}\n\n"
            "STRICTLY PRIVATE AND CONFIDENTIAL\n\n"
            "{intern_name}\n"
            "{address}\n\n"
            "As discussed with you, we are pleased to confirm your engagement as Policy Officer at FXIII ENHANCE PRIVATE LIMITED , "
            "with effect from 1 January 2027, as per the terms and conditions below:\n\n"
            "Role: {role}\n"
            "Start date: {start_date}\n"
            "Hours: {hours}\n"
            "Work mode: {work_mode}\n"
            "Compensation: {comp_monthly} INR (per month)\n"
            "Annual compensation: {comp_annual} INR\n"
            "Job type: {job_type}\n"
            "Annual Leaves: {annual_leaves}\n"
            "Notice: {notice_days} Days\n\n"
            "Please refer to:\n"
            "- Annexure I for the documentation to be submitted by you\n"
            "- Terms of Association\n\n"
            "Your Association with F13 Technologies will be governed by the attached 'Terms of Association'. You are required "
            "to carefully read and understand these terms of Association as a part of accepting this offer. As further detailed "
            "in the terms of Association, this offer and your association with F13 are subject to the satisfactory completion of "
            "verification and/or background or reference checks, which may occur at any time prior to or after your effective "
            "start date. The joining date is {start_date}.\n\n"
            "Additionally, on the date of joining the Company, you would be required to sign and agree to the terms and "
            "conditions of a service agreement. The clauses of this service agreement will not be applicable in cases where the "
            "Company may, in its sole discretion, elect to terminate your association.\n\n"
            "After acceptance of the offer of Association or any time during the course of your Association with the Company, "
            "you may be required to undergo a drug/alcohol/substance test based on the project you are deployed. This offer and "
            "your Association with F13 are contingent upon you completing particular tests as per the requirements of the Company "
            "and in the instance of failing these tests namely the drug/alcohol/substance test, the Company may, in its sole "
            "discretion, elect to terminate or suspend your Association immediately. Please take note of this, that if any "
            "information so presented by you comes out to be false, the Company may terminate your association immediately.\n\n"
            "In the event a government body/authority exercising its jurisdiction and statutory power/authority seeks "
            "information pertaining to any aspect of your association, the Company shall provide such information to the "
            "government body/authority without any notification to you. The foregoing shall be applicable to information "
            "pertaining to your Association being shared in pursuance of statutory requirements/compliance. You may belong to "
            "this category and your details will be disclosed to these authorities.\n\n"
            "To indicate your acceptance of this offer and Terms of Association with F13, please confirm your "
            "acceptance/rejection by signing a copy of this and revert back to us within the timeframe as directed by the HR "
            "team. If we do not receive your response within the timeframe suggested by the HR team, the terms of this "
            "Association Offer will be deemed to have been rejected by you, unless otherwise communicated to you by the Company "
            "in writing.\n\n"
            "Further, at the time of joining you are required to provide all documentation identified in Annexure-II along with "
            "a signed copy of this offer letter, Non-Disclosure Agreement and Terms of Association.\n\n"
            "We look forward to hearing from you. We wish you a successful career ahead of you and look forward to you joining us.\n\n"
            "Authorised Signatory\n"
            "FXIII ENHANCE PVT LTD"
        ),
    },
    {
        "key": "terms",
        "title": "Terms of Internship",
        "short_title": "Terms",
        "description": "Internship rules covering duties, hours, location, stipend, leave, termination, warranties, and general terms.",
        "default_body": (
            "TERMS OF INTERNSHIP\n\n"
            "Intern Name: {intern_name}\n"
            "Effective Date: {date}\n\n"
            "Your internship with FXIII ENHANCE PRIVATE LIMITED (\"Company\" or \"F13\") will be governed by the Company's "
            "policies, as modified, from time to time and at the Company's sole discretion, upon notice to you. The terms and "
            "conditions contained herein (\"Terms of Internship\") must be read in conjunction with Company policies. Any policy "
            "infraction will amount to a breach of your terms of internship and may lead to termination of your services. These "
            "Terms of Internship and policies shall be subject to modifications, from time to time, upon notice to you.\n\n"
            "1. Employee screening\n"
            "1.1 You acknowledge and agree that the Company has offered you an internship based on the specific information and "
            "records furnished by you or on your behalf. You will provide or arrange to provide any information and/or grant any "
            "consent or permission required by the Company and/or its agents from time to time to verify any such information "
            "and/or records and/or perform any background and/or reference checks. If, at any time, the Company believes, in its "
            "sole discretion, that there is a discrepancy or inaccuracy in or with respect to any information furnished by you "
            "or on your behalf, including any information, documents or certificates provided as proof of your qualifications and "
            "experience, or if you fail to cooperate with Company and/or its agents in conducting such verification and/or "
            "background and/or reference checks, Company may, in its sole discretion, elect to terminate or suspend your "
            "internship immediately.\n\n"
            "2. Duties\n"
            "The roles, responsibilities and duties appropriate to your designation or your internship, will be specified by the "
            "Company from time to time. The company may at any time, in its sole discretion, upon notice to you, alter or "
            "otherwise modify these roles, responsibilities and duties. Further, at any time, you may be required to provide "
            "services, directly or indirectly, to the Company and its affiliates and their employees, contractors and clients.\n\n"
            "3. Hours of Work\n"
            "3.1 The working days are Mondays to Saturdays.\n"
            "3.2 The company may at any time, in its sole discretion, require you to work beyond nine (9) hours a day upon "
            "notice to you.\n"
            "3.3 Out-of-business requirement, You may be required to work out of our client's office/site within India. During "
            "such a deployment you will be required to align your daily working hours and/or regular work week as per the client's "
            "working norms.\n\n"
            "4. Place of Internship\n"
            "4.1 You acknowledge and agree that you may be assigned, transferred or deputed to offices, departments or units of "
            "the Company and/or its affiliates and/or their contractors and clients, within India. Currently, your place of "
            "internship will be in Delhi.\n"
            "4.2 In the event of any assignment, transfer or deputation of your services, your stipend and other benefits may be "
            "adjusted in accordance with the Company's policies with respect to such an assignment, transfer or deputation.\n\n"
            "5. Compensation and Benefits (If applicable)\n"
            "5.1 You are eligible for compensation after completion of at least 30 days in the organisation and the stipend "
            "payouts shall occur on the 7th day of each calendar month.\n"
            "5.2 Your compensation may get reviewed and adjusted post-completion for one year with us.\n"
            "5.3 Unless otherwise provided by the Company, your salary/stipend shall be paid in monthly installments and in "
            "arrears. The total amount issued will be your salary/stipend less any statutory, standard, permissible or elected "
            "deductions or set-offs applicable to your internship.\n"
            "5.4 In addition to your stipend, you may receive other benefits, as applicable under the Company's benefits or "
            "similar policies. The company may, upon notice to you, at any time and in its sole discretion amend, suspend, vary "
            "and modify any of the terms and conditions of these benefits and/or policies. The compensation and/or benefits "
            "offered to you by the Company may be pro-rated depending on your effective start or effective termination date.\n\n"
            "6. Leave Policy\n"
            "The company's leave policy entitles employees to a total of 2 paid leaves per calendar month and may be modified "
            "by the Company at any time, in its sole discretion, upon notice to you.\n\n"
            "7. Termination\n"
            "7.1 The Company may terminate your internship at any time, for any reason, with or without cause, with immediate "
            "effect and without any notice or payment in lieu of notice.\n"
            "7.2 Upon the Company's notice to you, the Company may terminate your internship immediately if you are in breach "
            "of any of the terms contained herein or any of the Company's policies.\n"
            "7.3 The Company may terminate your internship immediately on the occurrence of:\n"
            "7.3.1 Embezzlement, intoxication or illegal drug abuse, unauthorized absence in excess of the Company leave policy, "
            "unauthorized disclosure or misuse or attempted unauthorized disclosure or misuse of the Company's Confidential "
            "Information, gross insubordination, or receipt or attempted receipt of any impermissible rebate, kickback or other "
            "similar remuneration or consideration in connection with any potential or existing opportunity for the Company and "
            "its affiliates and their employees, contractors and clients;\n"
            "7.3.2 Engaging in misconduct (willful, intentional or otherwise) during or in connection with the performance of "
            "your obligations hereunder or being arrested, charged or convicted in a criminal proceeding or similar proceeding "
            "that involves a matter which Company believes, in its sole discretion, may affect the performance of your obligations "
            "hereunder, may affect the Company and/or its affiliates and their employees, contractors and/or clients or may "
            "otherwise bring the Company and/or its affiliates and their employees, contractors and/or clients any disrepute, "
            "whether or not such matter is directly related to the affairs of the Company and/or its affiliates and their "
            "employees, contractors or clients; and/or\n"
            "7.3.3 Involvement in any act of moral turpitude.\n"
            "7.4 You may at any time terminate your internship by giving the Company Seven (7) calendar days prior written "
            "notice, post completion of your probation. Upon providing such notice, approval of any request for early release "
            "and/or any kind of waiver will be granted at the sole discretion of the Company and will be subject to the terms "
            "and conditions of the Company, including and not limited to the recovery in lieu of notice period not served.\n"
            "7.5 During the probationary period highlighted in your offer letter, if the Company terminates your internship, it "
            "shall not be liable to pay any compensation, payment in lieu of notice, severance or damages of any kind, save for "
            "any stipend or salary accrued and unpaid up to the date of termination.\n"
            "7.5.1 If you intend to resign during the probationary period, you shall give written notice of your resignation. "
            "The Company shall decide, at its sole discretion, whether you are required to serve a notice period of up to seven "
            "(7) calendar days or are to be relieved earlier or immediately. If the Company relieves you early, it shall not be "
            "liable to pay any compensation for the unserved portion of the notice period.\n\n"
            "8. Consequences of termination\n"
            "8.1 Upon termination or expiration of your internship, for any reason, or as otherwise requested by the Company, you "
            "will return to the Company:\n"
            "8.1.1 Any property belonging to the Company, that is in your possession, custody or control, including but not "
            "limited to laptop computer, software, mobile phone, identity card, access card and other devices with details of any "
            "passwords or user IDs installed therein; and\n"
            "8.1.2 All Confidential Information and any Work Product, including any documents and information, and any other "
            "documents or any written or machine-readable material relating to the business and affairs of the Company or third "
            "parties that you have obtained access to by virtue of your internship with the Company, of whatever description or "
            "in whatever form, tangible or intangible, in your possession, custody or control together with copies, notes or "
            "summaries of such documents and your own working papers which are derived of/or based on such documents or work product.\n"
            "8.2 After termination or expiration of your internship, you shall not make any representations to any third person, "
            "entity or corporation for or on behalf of the Company, including the use of the name of the Company or the logo of "
            "the Company. You shall also inform all concerned parties, as well as update all your professional references or "
            "social media accounts, including but not limited to your LinkedIn and Facebook profile, to reflect that you are no "
            "longer associated with the Company in any capacity whatsoever.\n"
            "8.3 During your internship, and thereafter, you shall not make any adverse written or oral statement or take any "
            "action, directly or indirectly, which you know or reasonably should know to be disparaging or negative concerning "
            "the Company publicly (including on any form of social media) or otherwise, except as allowed or required by law. You "
            "shall also refrain from suggesting to anyone that any written or oral statements be made which you know or reasonably "
            "should know to be disparaging or negative concerning the Company, or from urging or influencing any person to make "
            "any such statement.\n"
            "8.4 Upon termination or expiration of your internship, for any reason, amounts due or payable, from, or to you by "
            "the Company shall be settled in full and an acknowledgement of such settlement shall be recorded in writing.\n"
            "8.5 Upon termination or expiration of your internship, for any reason, the Company shall be entitled to, at its sole "
            "discretion, pursue any remedy available in law or in contract to ensure settlement of any amounts owed by you "
            "hereunder, including costs and expenses incurred towards your training.\n"
            "8.6 Any termination of internship or these Terms of Internship by the Company shall be without any further liability "
            "of the Company and its affiliates and their employees, contractors or clients to you or to your successors-in-interest "
            "or assigns.\n"
            "8.7 Company, in cases of data theft, failure to return Company property and/or compromise of Company confidential "
            "information or any other violation of your obligations under this clause 11, non-settlement of monetary dues, by the "
            "employee, shall be entitled to, at its sole discretion, withhold the relieving letter and all other documents regarding "
            "your internship hereunder.\n\n"
            "9. Mode of Communication\n"
            "Other than general notices, which may be intimated by email, general notice, announcement on the Company's website, "
            "bulletin e-mail, bulletin boards and other similar postings, notices will be provided to you in person, by email or "
            "by post at the address given by you at the time of your internship or such other address as may be intimated by you "
            "to the management thereafter.\n\n"
            "10. Non-Compete\n"
            "During the term of your internship or these Terms of Internship, you will not, directly or indirectly, either alone "
            "or jointly with or as manager, agent, consultant or employee of any person, firm or Company, engage yourself in any "
            "activity or business which could result in direct or indirect competition with the business of the Company.\n\n"
            "11. Warranties\n"
            "11.1 You warrant that your internship Company will not violate or otherwise conflict with any agreement (oral or "
            "otherwise) to which you are or have been a party.\n"
            "11.2 You warrant that you have satisfactorily completed all of your obligations under any internship contract or "
            "other contract or agreement with Company(ies), person(s) or entity(ies) that previously employed or contracted with "
            "you and that any previous internship contract and/or relationships have terminated and/or expired prior the effective "
            "start date at the Company.\n"
            "11.3 You hereby represent and warrant that you shall not bring into F13 premises (or use in any manner) any "
            "third-party documents (regardless of media) or materials (including but not limited to trade secrets) with yourself "
            "to F13, including any such documents or materials from your previous employer. To the extent you feel that your "
            "internship at F13 would require you to bring any third-party documents or materials to F13 you shall not bring any "
            "such documents or materials unless you have taken all permissions/approvals from the third parties before accepting "
            "the offer from F13. You further represent and warrant that you have not and will not inappropriately, or attempt to, "
            "use or disclose any confidential or proprietary information obtained from a third party or otherwise. You agree and "
            "acknowledge that a breach of this provision shall entitle F13 to terminate your services with immediate effect.\n"
            "11.4 You warrant that you will comply with all of the Company's policies and standards (including the Company's Code "
            "of Business Ethics) in effect from time to time and shall perform your services in a professional manner and in a "
            "manner consistent with the ethical and professional standards of Company or otherwise as applicable to the services "
            "provided by you hereunder.\n"
            "11.5 You warrant that you possess all the requisite certificates, licenses, permits, work visas, and clearances to be "
            "able to lawfully and rightfully perform the services as required hereunder.\n\n"
            "12. Indemnification\n"
            "You agree to indemnify the Company and its affiliates for any losses or damages sustained by the Company and its "
            "affiliates which are caused by or related to your breach of any of the provisions contained in this Terms of Internship.\n\n"
            "13. General\n"
            "13.1 These Terms of Internship and your internship is personal to you and you cannot assign, subcontract or transfer "
            "your obligations hereunder to any other person or entity. F13 may assign these Terms of Internship, in part or whole, "
            "upon notice to you. No delay or failure by F13 to exercise any of its powers, rights or remedies under these Terms of "
            "Internship will operate as a waiver of such powers, rights or remedies. If any provision of these Terms of Internship "
            "is held by any competent authority to be invalid or unenforceable, the validity of the other provisions and the "
            "remainder of these Terms of Internship shall not be affected.\n"
            "You shall not make any announcement concerning the Company and its affiliates and their employees, contractors or "
            "clients without the Company's prior written consent and you shall not use or disclose the name, trademark, domain "
            "name, service mark, logo or any other intellectual property of Company and its affiliates and their employees, "
            "contractors or clients.\n"
            "These Terms of Internship will be construed in accordance with and governed by the Laws of India. These Terms of "
            "Internship, together with the offer letter (and any attachments thereto), are the exclusive and entire agreement "
            "between the parties relating to its subject matter and supersedes all prior and contemporaneous discussions, "
            "agreements, negotiations, representations, and proposals relating to the subject matter hereof.\n\n"
            "14. Interchangeable Terms\n"
            "For purposes of all provisions in this document, the terms F13, F13 Technologies and FXIII Enhance Private Limited "
            "shall have the same meaning and shall be interchangeable.\n\n"
            "I have read, understood and agree to the terms and conditions as set forth in these Terms of Internship. My "
            "acceptance is as of the day and year written below.\n\n"
            "FXIII ENHANCE PVT LTD | Terms of Internship | Candidate's Signature: ______________________   Date: ____________"
        ),
    },
    {
        "key": "nda",
        "title": "Intern Non-Disclosure Agreement (NDA)",
        "short_title": "NDA",
        "description": "Full confidentiality and non-disclosure agreement protecting company and client information.",
        "default_body": (
            "INTERN NON-DISCLOSURE AND CONFIDENTIALITY AGREEMENT\n\n"
            "This Intern Non-Disclosure and Confidentiality Agreement (this \"Agreement\") is entered into as of {date} "
            "(the \"Effective Date\") by and between FXIII ENHANCE PRIVATE LIMITED, incorporated under Companies Act 2013, by "
            "the Government of India (the \"Company\"), and {intern_name}, an intern of the Company (the \"Intern\"). The above "
            "parties may be referred to singularly as a \"Party\" or collectively as the \"Parties\".\n\n"
            "The Company hired Intern as [Enter Intern Title] pursuant to the terms and conditions of that certain Internship "
            "Agreement executed between the Parties on {date} (the \"Internship Agreement\"). In connection with the Intern's "
            "duties under the Internship Agreement, the Company may disclose to the Intern certain confidential and proprietary "
            "information unique and valuable to its ongoing business operations. In consideration of the Intern's employment by "
            "the Company and the covenants and mutual promises contained herein, the Parties agree as follows:\n\n"
            "1. Confidential Information. The term \"Confidential Information\" as used in this Agreement shall mean any data, "
            "information, or knowledge disclosed by the Company to the Intern and not generally known to the public, including "
            "but not limited to:\n"
            "a. The Company's business or operational plans or activities, existing or contemplated markets, advertising "
            "initiatives, methods of operation, products, or services;\n"
            "b. The Company's suppliers or logistics data;\n"
            "c. The Company's customer or supplier lists, cost of goods or services, profits and losses, budgeting, past or "
            "future sales, or financial information;\n"
            "d. The Company's schematics, designs, software source or object code, compressed or uncompressed binaries, "
            "inventions, patents or patent applications or illustrations;\n"
            "e. The Company's existing or contemplated designs, models or platforms, formulas, research, notes, or analytical data;\n"
            "f. The Company's management, board of directors, affiliates, suppliers, customers, employees, or third-party contractors;\n"
            "g. The Company's history, entity structure, accounts, or goodwill; the Company's copyrights, trademarks, trade "
            "secrets, patents, trade names, moral rights, or any other tangible or intangible rights, whether registered or unregistered;\n"
            "h. The Company's technical systems, processes, methods, algorithms, computational schemas, know-how, or trade secrets;\n"
            "i. The Company's employees, salaries, job related functions, duties or responsibilities; the Company's written, "
            "auditory or electronic communications;\n"
            "j. Any information that if disclosed, whether true or untrue, could harm the goodwill or reputation of the Company "
            "or the Company's management, board of directors, affiliates, suppliers, customers, employees, third-party contractors, "
            "methods of operation, products, or services; or\n"
            "k. Any other information of any of whatever kind and nature that the Company desires to maintain confidential.\n\n"
            "2. Exclusions to Confidential Information. The obligation of confidentiality with respect to Confidential Information "
            "will not apply to any information:\n"
            "a. If the information is or becomes publicly known and available other than as a result of prior unauthorized "
            "disclosure by the Intern;\n"
            "b. If the information is or was received by the Intern from a third-party source which, to the best knowledge of "
            "the Intern, is or was not under a confidentiality obligation to the Company with regard to such information;\n"
            "c. If the information is disclosed by the Intern with the Company's prior written permission and approval;\n"
            "d. If the information is independently developed by the Intern prior to disclosure by the Company and without the "
            "use and benefit of any of the Company's Confidential Information; or\n"
            "e. If the Intern is legally compelled by applicable law, by any court, governmental agency, or regulatory authority "
            "or subpoena or discovery request in pending litigation, but only if, to the extent lawful, the Intern gives prompt "
            "written notice of that fact to the Company prior to disclosure so that the Company may request a protective order "
            "or other remedy, the Intern may disclose only such portion of the Confidential Information which it is legally "
            "obligated to disclose.\n\n"
            "3. Obligation to Maintain Confidentiality. With respect to Confidential Information:\n"
            "a. The Intern agrees to retain the Confidential Information in strict confidence, to protect the security, "
            "integrity, and confidentiality of such information and to not permit unauthorized access to or unauthorized use, "
            "disclosure, publication, or dissemination of Confidential Information except in conformity with this Agreement.\n"
            "b. Confidential Information is and will remain the sole and exclusive property of the Company and will not be "
            "disclosed or revealed by the Intern, except (i) to other employees of the Company who have a need to know such "
            "information and agree to be bound by the terms of this Agreement or (ii) with the Company's express prior written consent.\n"
            "c. The Intern agrees that, in the event the Intern must download, access, process, transfer or otherwise communicate "
            "Confidential Information, the Intern will comply with all laws and regulations applicable to exports and re-exports "
            "of data and information and will not, directly or indirectly, export or re-export any Confidential Information in "
            "violation of such laws and regulations, including without limitation, those prohibiting export or re-export to "
            "restricted countries or without governmental authorization.\n"
            "d. The Intern agrees that Confidential Information is intended for civil purposes only and will not, directly or "
            "indirectly, download, access, process, transfer or otherwise communicate Confidential Information or any part thereof "
            "to military, paramilitary or civil entities, \"institutes,\" \"academies\" nor any country subject to Pakistan, Middle "
            "East, United States, United Nations or Organizations for Security and Co-Operation in Europe sanctions for any "
            "military or violent purpose, such as use in nuclear, biological or chemical weapons.\n"
            "e. Upon termination of this Agreement or at the request of the Company, the Intern will ensure that all Confidential "
            "Information and all documents, memoranda, notes and other writings or electronic records prepared by the Intern that "
            "include or reflect any Confidential Information in the Intern's actual or constructive possession are returned to the "
            "Company within three business days.\n"
            "f. The obligation not to disclose Confidential Information shall survive the termination of this Agreement, and at no "
            "time will the Intern be permitted to disclose Confidential Information, except to the extent that such Confidential "
            "Information is excluded from the obligations of confidentiality under this Agreement pursuant to Paragraph 2 above. "
            "The obligation not to disclose Confidential Information shall remain in effect until three years following the "
            "Intern's termination of the internship by the Company, except to the extent that such Confidential Information is "
            "excluded from the obligations of confidentiality under this Agreement pursuant to Paragraph 2 above.\n\n"
            "4. Disclaimer. There is no representation or warranty, express or implied, made by the Company as to the accuracy or "
            "completeness of any of its Confidential Information.\n\n"
            "5. Remedies. The Intern acknowledges that use or disclosure of any confidential and proprietary information in a "
            "manner inconsistent with this Agreement will give rise to irreparable injury for which damages would not be an "
            "adequate remedy. Accordingly, in addition to any other legal remedies which may be available at law or in equity, "
            "the Company shall be entitled to equitable or injunctive relief against the unauthorized use or disclosure of "
            "confidential and proprietary information. The Company shall be entitled to pursue any other legally permissible "
            "remedy available as a result of such breach, including but not limited to damages, both direct and consequential. "
            "In any action brought by the Company under this Section, the Company shall be entitled to recover its attorney's "
            "fees and costs from the Intern.\n\n"
            "6. Notices. All notices given under this Agreement must be in writing. A notice is effective upon receipt and shall "
            "be sent via one of the following methods: delivery in person, overnight courier service, certified or registered mail, "
            "postage prepaid, return receipt requested, addressed to the Party to be notified at the below address or by facsimile "
            "at the below facsimile number or in the case of either Party, to such other party, address or facsimile number as such "
            "Party may designate upon reasonable notice to the other Party.\n"
            "FXIII ENHANCE PRIVATE LIMITED\n"
            "47, Rao Harnath Marg,\n"
            "Kapashera, New Delhi -37\n"
            "Ph.: +91 93544 30 300\n"
            "[Intern's Name & Address Below]\n\n"
            "7. Termination. This Agreement will terminate on the earlier of: (a) the written agreement of the Parties to "
            "terminate this Agreement; (b) the cessation of the Intern's internship; or (c) One year from the date hereof.\n\n"
            "8. Amendment. This Agreement may be amended or modified only by a written agreement signed by both of the Parties.\n\n"
            "9. Jurisdiction. This Agreement will be governed by and construed in accordance with the laws of India, without "
            "regard to the principles of conflict of laws. Any dispute arising from this Agreement shall be resolved in the courts "
            "of New Delhi through binding arbitration conducted in accordance with the rules of the Government of India.\n\n"
            "10. No Offer or Sale. Nothing in this Agreement will be deemed a sale or offer for sale of Confidential Information "
            "nor obligate the Company to grant the Intern a license or any rights, by statute, common law theory of estoppel or "
            "otherwise, to Confidential Information.\n\n"
            "11. Entire Agreement. This Agreement constitutes the entire agreement between the Parties and supersedes all prior "
            "or contemporaneous negotiations, discussions or agreements, whether written or oral, regarding the subject matter hereof.\n\n"
            "12. Miscellaneous. No joint venture, partnership or agency relationship exists between the Intern, the Company or "
            "any third-party as a result of this Agreement. This Agreement will inure to the benefit of and be binding on the "
            "respective successors and permitted assigns of the parties. Neither Party may assign its rights or delegate its duties "
            "under this Agreement without the other Party's prior written consent. In the event that any provision of this Agreement "
            "is held to be invalid, illegal or unenforceable in whole or in part, the remaining provisions shall not be affected "
            "and shall continue to be valid, legal and enforceable as though the invalid, illegal or unenforceable parts had not "
            "been included in this Agreement. Neither Party will be charged with any waiver of any provision of this Agreement, "
            "unless such waiver is evidenced by a writing signed by the Party and any such waiver will be limited to the terms "
            "of such writing.\n\n"
            "IN WITNESS WHEREOF, the Parties hereto have executed this Agreement as of the date first written above.\n\n"
            "INTERN\n"
            "Name: {intern_name}\n"
            "By: ______________________\n\n"
            "COMPANY\n"
            "FXIII ENHANCE PRIVATE LIMITED\n"
            "By: ______________________\n"
            "Name:\n"
            "Title:"
        ),
    },
    {
        "key": "notice",
        "title": "Notice & Annexure-I (Code of Conduct)",
        "short_title": "Notice / Code",
        "description": "Workplace communication notice, complete Code of Conduct (Annexure-I), and ethical communication principles.",
        "default_body": (
            "NOTICE\n"
            "Date: {date}\n\n"
            "Dear {intern_name} (Trainee/Intern),\n\n"
            "The following notice is to bring under your attention certain company policies and code of conduct, related to your "
            "association with us.\n\n"
            "Here are the few key points, you should consider:\n"
            "1. Prefer e-mail as your mode of communication with the team/peers and the organisation, only in unavoidable "
            "circumstances connect over a telephonic call during the business hours and on weekdays.\n"
            "2. Avoid communication on weekends, as there might be delay in response from the receiver.\n"
            "3. Do not use Instant Messaging apps for any communication with the organisation/supervisor/teammates.\n"
            "4. Do not create any Unofficial groups, as this may lead to hearsay and grapevine communication, which might not "
            "be towards the best interest of your association with the company and might be misleading.\n"
            "5. The organisation has its own policies, process and code of conduct. You will be informed about the information "
            "related to your association, job profile, relevant processes, schedule and Key Responsibilities Areas (if any) only "
            "on Need To Know Basis and As In When Needed.\n"
            "6. Please follow professional tone and email etiquette to communicate within or outside the organisation.\n"
            "7. As you have also signed a Non Disclosure Agreement which binds you with certain clauses due to which you are not "
            "expected to share anything directly or indirectly with or without the company's consent or approval from the "
            "competent authority, as signed in NDA, the first party is the company and second party is the candidate, which "
            "clearly means any person apart from these two entities will be considered as third party. Third party here includes "
            "(but is not limited to) your peers, colleagues, parents, academicians, friends, vendors, clients, officials. "
            "Henceforth, you are not supposed to do any communication or discussion outside or within the organisation without "
            "consent from the company or notifying the competent authority, whatsoever it be related to.\n"
            "8. Please address all your queries via e-mail and expect a response within 24 hours.\n\n"
            "In addition, the below mentioned (Annexure-I) guidelines/instructions are for your better understanding related to "
            "the company policies, confidential information, code of conduction and ethical communication. Please go through "
            "the guidelines below thoroughly and strictly adhere to the information mentioned in this document. Violation of the "
            "guidelines might lead to a strict action against the trainee as per the company policies.\n\n"
            "Authorised Signatory\n"
            "FXIII ENHANCE PVT LTD\n\n"
            "========================================================================\n\n"
            "ANNEXURE-I: F13 CODE OF CONDUCT\n\n"
            "The F13 Code of Conduct is one of the ways we put company's values into practice. It's built around the recognition "
            "that everything we do in connection with our work at F13 will be, and should be, measured against the highest possible "
            "standards of ethical business conduct. We set the bar that high for practical as well as aspirational reasons: Our "
            "commitment to the highest standards helps us hire great people, build great products, and attract loyal users. "
            "Respect for our users, for the opportunity, and for each other are foundational to our success, and are something we "
            "need to support every day.\n\n"
            "So please do read the Code and F13's values, and follow both in spirit and letter, always bearing in mind that each "
            "of us has a personal responsibility to incorporate, and to encourage other people at F13 to incorporate, the principles "
            "of the Code and values into our work. And if you have a question or ever think that one of your colleagues or the "
            "company as a whole may be falling short of our commitment, don't be silent. We want - and need - to hear from you.\n\n"
            "Who Must Follow Our Code?\n"
            "We expect all of our employees and Board members to know and follow the Code. Failure to do so can result in "
            "disciplinary action, including termination of employment. Moreover, while the Code is specifically written for F13 "
            "employees/interns and Board members, we expect members of our extended workforce (temps, vendors, and independent "
            "contractors) and others who may be temporarily assigned to perform work or services for F13 to follow the Code in "
            "connection with their work for us. Failure of a member of our extended workforce or other covered service provider to "
            "follow the Code can result in termination of their relationship with F13.\n\n"
            "1. Make sure that information that is classified as \"Need to Know\" or \"Confidential\" in F13's Data Classification "
            "Guidelines is handled in accordance with those Guidelines and F13's Data Security Policy. At times, a particular "
            "project or negotiation may require you to disclose Need to Know or Confidential information to an outside party: "
            "Disclosure of that information should be on an \"only as needed\" basis and only under a non-disclosure agreement. "
            "In addition, F13 policy may require a prior security assessment of the outside party that is to receive the "
            "confidential information. Be sure to conduct the appropriate due diligence and have the appropriate agreement in place "
            "before you disclose the information.\n"
            "There are, of course, \"grey areas\" in which you will need to apply your best judgment in making sure you don't "
            "disclose any confidential information. Suppose a friend who works at a non-profit organisation asks you informally how "
            "to improve the F13 search ranking of the group's website: Giving your friend site-optimisation tips available in "
            "public articles and on websites isn't likely to be a problem, but giving tips that aren't publicly known definitely "
            "would be. If you're in a grey area, be cautious in what advice or insight you provide or, better yet, ask for guidance "
            "from Ethics & Compliance.\n"
            "And don't forget about pictures you and your guests take at F13 - it is up to you to be sure that those pictures "
            "don't disclose confidential information.\n"
            "Finally, some of us will find ourselves having family or other personal relationships with people employed by our "
            "competitors or business partners. As in most cases, common sense applies. Don't tell your significant other or family "
            "members anything confidential, and don't solicit confidential information from them about their company.\n\n"
            "You probably know that our policy is to be extremely careful about disclosing confidential proprietary information. "
            "Consistent with that, you should also ensure your outside communications (including online and social media posts) do "
            "not disclose confidential proprietary information or represent (or otherwise give the impression) that you are speaking "
            "on behalf of F13 unless you're authorised to do so by the company. The same applies to communications with the press. "
            "Finally, check with your manager and Corporate Communications before accepting any public speaking engagement on "
            "behalf of the company. In general, before making any external communication or disclosure, you should consult our "
            "Employee Communications Policy and our Communications and Disclosure Policy.\n\n"
            "The main purpose of a code of conduct is to set and maintain a standard for acceptable behaviour to all stakeholders in "
            "a company. It is a reminder to the employees of what is expected from them. It further highlights that their actions "
            "should be always aligned with the ethos of the business. In addition, it should provide understanding of consequences "
            "and disciplinary actions if the conduct is broken.\n"
            "It is often believed to be the same as code of ethics. However, that is not the case. A code of conduct provides "
            "guidelines about acceptable behaviour, while a code of ethics is a set of principles about a company's judgement.\n"
            "As previously mentioned, code of conduct for employees is likely to differ across industries, although it should reflect on:\n"
            "- The professional standards and behaviour expected from the employees, interns, freelancers, partners and other "
            "relevant stakeholders in the organisation.\n"
            "- Integrity and ethical standards of the company demonstrating the core values of the business which may include "
            "integrity itself, transparency or honesty among others. It is imperative the document clearly outlines how to handle "
            "any conflict and what is expected if conflict of interests occurs from the stakeholders.\n"
            "- Level of professionalism the employees should adopt in following the reputation and standards of the business. The "
            "expected behaviour should be aligned to the nature of the profession itself.\n\n"
            "There are certain workplace rules which you have to follow being a part of any organisation and it is high time for "
            "you to understand that organisations do not work like academic institutions. There is a proper structure, process, "
            "code and policy related to anything and everything you do directly or indirectly within or related to the organisation.\n\n"
            "For your clarification there are certain clauses as mentioned in the non-disclosure agreement related to sharing of "
            "the confidential information:\n"
            "In connection with the Employee's duties under the Employment Agreement, the Company may disclose to the Employee "
            "certain confidential and proprietary information unique and valuable to its ongoing business operations. In "
            "consideration of the Employee's employment by the Company and the covenants and mutual promises contained herein, the "
            "Parties agree as follows:\n"
            "1. Confidential Information. The term \"Confidential Information\" as used in this Agreement shall mean any data, "
            "information, or knowledge disclosed by the Company to the Employee and not generally known to the public, including "
            "but not limited to:\n"
            "a. The Company's business or operational plans or activities, existing or contemplated markets, advertising initiatives, "
            "methods of operation, products, or services;\n"
            "b. The Company's suppliers or logistics data;\n"
            "c. The Company's customer or supplier lists, cost of goods or services, profits and losses, budgeting, past or future "
            "sales, or financial information;\n"
            "d. The Company's schematics, designs, software source or object code, compressed or uncompressed binaries, inventions, "
            "patents or patent applications or illustrations;\n"
            "e. The Company's existing or contemplated designs, models or platforms, formulas, research, notes, or analytical data;\n"
            "f. The Company's management, board of directors, affiliates, suppliers, customers, employees, or third-party contractors;\n"
            "g. The Company's history, entity structure, accounts, or goodwill; the Company's copyrights, trademarks, trade secrets, "
            "patents, trade names, moral rights, or any other tangible or intangible rights, whether registered or unregistered;\n"
            "h. The Company's technical systems, processes, methods, algorithms, computational schemas, know-how, or trade secrets;\n"
            "i. The Company's employees, salaries, job related functions, duties or responsibilities; the Company's written, "
            "auditory or electronic communications;\n"
            "j. Any information that if disclosed, whether true or untrue, could harm the goodwill or reputation of the Company or "
            "the Company's management, board of directors, affiliates, suppliers, customers, employees, third-party contractors, "
            "methods of operation, products, or services; or\n"
            "k. Any other information of any of whatever kind and nature that the Company desires to maintain confidential.\n\n"
            "2. Exclusions to Confidential Information. The obligation of confidentiality with respect to Confidential Information "
            "will not apply to any information:\n"
            "a. If the information is or becomes publicly known and available other than as a result of prior unauthorised "
            "disclosure by the Employee;\n"
            "b. If the information is or was received by the Employee from a third-party source which, to the best knowledge of the "
            "Employee, is or was not under a confidentiality obligation to the Company with regard to such information;\n"
            "c. If the information is disclosed by the Employee with the Company's prior written permission and approval;\n"
            "d. If the information is independently developed by the Employee prior to disclosure by the Company and without the "
            "use and benefit of any of the Company's Confidential Information; or\n"
            "e. If the Employee is legally compelled by applicable law, by any court, governmental agency, or regulatory authority "
            "or subpoena or discovery request in pending litigation, but only if, to the extent lawful, the Employee gives prompt "
            "written notice of that fact to the Company prior to disclosure so that the Company may request a protective order or "
            "other remedy, the Employee may disclose only such portion of the Confidential Information which it is legally obligated to disclose.\n\n"
            "3. Obligation to Maintain Confidentiality. With respect to Confidential Information:\n"
            "a. The Employee agrees to retain the Confidential Information in strict confidence, to protect the security, integrity, "
            "and confidentiality of such information and to not permit unauthorised access to or unauthorised use, disclosure, "
            "publication, or dissemination of Confidential Information except in conformity with this Agreement.\n"
            "b. Confidential Information is and will remain the sole and exclusive property of the Company and will not be "
            "disclosed or revealed by the Employee, except (i) to other employees of the Company who have a need to know such "
            "information and agree to be bound by the terms of this Agreement or (ii) with the Company's express prior written consent.\n"
            "c. The Employee agrees that, in the event the Employee must download, access, process, transfer or otherwise "
            "communicate Confidential Information, the Employee will comply with all laws and regulations applicable to exports and "
            "re-exports of data and information and will not, directly or indirectly, export or re-export any Confidential "
            "Information in violation of such laws and regulations, including without limitation, those prohibiting export or "
            "re-export to restricted countries or without governmental authorisation.\n"
            "d. The Employee agrees that Confidential Information are intended for civil purposes only and will not, directly or "
            "indirectly, download, access, process, transfer or otherwise communicate Confidential Information or any part thereof "
            "to military, paramilitary or civil entities, \"institutes,\" \"academies\" nor any country subject to Pakistan, Middle "
            "East, United States, United Nations or Organisations for Security and Co-Operation in Europe sanctions for any "
            "military or violent purpose, such as use in nuclear, biological or chemical weapons.\n"
            "e. Upon termination of this Agreement or at the request of the Company, the Employee will ensure that all Confidential "
            "Information and all documents, memoranda, notes and other writings or electronic records prepared by the Employee that "
            "include or reflect any Confidential Information in the Employee's actual or constructive possession are returned to the "
            "Company within three business days.\n"
            "f. The obligation not to disclose Confidential Information shall survive the termination of this Agreement, and at no "
            "time will the Employee be permitted to disclose Confidential Information, except to the extent that such Confidential "
            "Information is excluded from the obligations of confidentiality under this Agreement pursuant to Paragraph 2 above. "
            "The obligation not to disclose Confidential Information shall remain in effect until three years following the "
            "Employee's termination of employment by the Company, except to the extent that such Confidential Information is "
            "excluded from the obligations of confidentiality under this Agreement pursuant to Paragraph 2 above.\n\n"
            "Conflicts of Interest\n"
            "F13 Personnel are expected to use their judgment to act, at all times and in all ways, in the best interests of the "
            "company while performing their job duties. As such, company Personnel should attempt to avoid actual or apparent "
            "conflicts of interest. A conflict of interest exists when your personal interests interfere with the best interests of "
            "the company. For example, a conflict of interest may occur when you or a family member receive a personal benefit as "
            "a result of your position with the company. Similarly, you may not use your position at F13 to request personal "
            "benefits for yourself or your family members. A conflict of interest may also arise from your personal relationship "
            "with a customer, supplier, vendor, competitor, business partner, or other company Personnel, if that relationship "
            "impairs or may be perceived to impair your objective business judgment. Other specific areas of potential conflict of "
            "interest include external business relationships, serving on boards, personal investments, gifts, entertainment, "
            "corporate opportunities, and certain personal relationships with other F13 Personnel.\n"
            "The best rule for any situation that appears to present a conflict of interest is to \"abstain and disclose\". If it "
            "is not possible to avoid participating in the event or activity creating the conflict, (1) promptly disclose the "
            "potential conflict to your supervisor and submit a request to the Conflicts Committee using the online tool, and (2) "
            "avoid participating in decisions and discussions that might raise the appearance of a conflict until you receive "
            "appropriate guidance from the HR.\n\n"
            "You are responsible for your words and your reach.\n"
            "What you say and do matters and can have lasting impact. Be respectful in your comments about (and to) your fellows.\n"
            "As a part of F13, your comments--wherever you make them--can have a serious impact on other employees/interns, "
            "yourself and our company. We're all free to raise concerns and respectfully question and debate the company's "
            "activities--that's part of our culture. Be sure to speak with good information. Don't assume you have the full story, "
            "and take care not to make false or misleading statements about F13's services or business that could undermine trust "
            "in our products and the work that we do.\n"
            "Here are some key things to remember as you communicate:\n"
            "- Be responsible. What you say and do matters. You're responsible for your words and actions and you'll be held "
            "accountable for them.\n"
            "- Be helpful. Your voice is your contribution - make it productive.\n"
            "- Be thoughtful. Your statements can be attributed to F13 regardless of your intent, and you should be thoughtful "
            "about making statements that could cause others to make incorrect assumptions.\n\n"
            "2. Do your part to keep F13 a safe, productive, and inclusive environment for everyone.\n"
            "While sharing information and ideas with colleagues helps build community, disrupting the workday to have a raging "
            "debate over politics or the latest news story does not. Our primary responsibility is to do the work we've each been "
            "hired to do, not to spend working time on debates about non-work topics. Avoid conversations that are disruptive to "
            "the workplace or otherwise violate F13's workplace policies. Managers are expected to address discussions that violate "
            "those rules.\n\n"
            "Ethical Communication\n"
            "Ethical communication is a type of communication that is predicated upon certain business values, such as being "
            "truthful, concise, and responsible with one's words and the resulting actions. As a set of principles, ethical "
            "communication understands that one's thoughts must be conveyed and expressed effectively and concisely, and that the "
            "resulting actions or consequences will potentially be based solely on how the message was communicated. Thus, ethical "
            "communication defines a framework or set of acceptable communication principles that align with an enterprise's "
            "overarching code of conduct or code of ethics.\n\n"
            "Principles of Ethical Communication at F13\n"
            "There are a myriad of core principles associated with ethical communication, starting with the core value of honesty "
            "that all other values are connected to. However, it can be said that there is a value underlying honesty (with regard "
            "to ethical communication) and that is emotional intelligence/empathy as the precursor of all soft skills, which allows "
            "all personnel to be understood, and to effectively communicate with others. Emotional intelligence, within the "
            "framework of ethical communication, allows one to understand the needs of others, and meet those needs in the most "
            "efficient manner possible as if you were in their shoes.\n\n"
            "1. Be Truthful And Honest\n"
            "Being honest means communicating what is known to be true (only 100 percent the facts) to a listener, with no intent "
            "to deceive or present only parts of the truth. It also means being as objective as possible, that is, not tailoring "
            "the story based on what the speaker wants the listener to believe. Letting the listener take the data that is "
            "objectively presented and believe what they choose to believe is a core goal of ethical communication. Ethical "
            "communication should be based on accurate information and facts - in a word, do not lie.\n\n"
            "2. Active Listening\n"
            "Hearing someone and listening to them are two different things. In order for ethical communication to be effective, it "
            "is necessary for the recipient to pro-actively listen to the speaker, and to not just hear what they want to hear, or "
            "to hear only parts of the conversation. This also means asking questions when any point is not completely understood, "
            "for the sake of clarification.\n\n"
            "3. Speak Non-Judgmentally\n"
            "Ethically and concisely communicating means speaking in a non-judgmental manner with every recipient, negating "
            "unnecessary conflict, which typically creates a breakdown in communication and causes misunderstandings. Unnecessary "
            "conflict is never good for any business, and such conflicts usually result from unethical communications, with "
            "judgmental, accusatory, and overly-critical comments often being the catalyst for such breakdowns in communication.\n\n"
            "4. Speak From Your Own Experience\n"
            "Bringing your personal experience into a dialogue with business listeners is important, providing backup for your "
            "arguments with something more tangible. Such a communication method (experiential communication) paints a complete "
            "picture for your audience and helps to prove your points so that the listeners have a better understanding of what is "
            "being said.\n\n"
            "5. Consider the Receiver's Preferred Communication Channel\n"
            "You risk losing an audience if you use a communication channel that is not preferred by your intended receiver. To "
            "effectively communicate with your listeners, use the most preferred communication channel, whether that be face-to-face, "
            "email, conference call, phone call, etc. During your association with us, the preferred communication channel is email "
            "only and in case of emergencies/unavoidable circumstances it can be a phone call within business hours. Also, when "
            "presenting data to a business audience, be aware of the preferred method of presentation for that business, whether it "
            "be graphs, slides, PowerPoint presentations, etc. Additionally, since body language is very important, it is often "
            "preferred to meet business clients face-to-face.\n\n"
            "6. Strive To Understand\n"
            "While it is important to be proactive in listening, it is important for listeners to also strive to fully understand "
            "what is being said before responding. While asking for clarification or confirmation of a point is fine, many times "
            "questions that listeners pose have already been answered. Listeners should think about what has been said before "
            "constructing a reply. Reading \"in between the lines\" is also an important skill that allows for understanding what "
            "isn't said, but was implicitly said or implied.\n\n"
            "7. Avoid A Negative Tone\n"
            "Ethically communicating assumes the speaker will avoid rudeness, be polite and professional, and have tact. The "
            "ethical communicator knows that it's not only important what you say, but how you say it. Tone is one of the most "
            "critical facets of communication. A listener may miss the meaning altogether if the tone is wrong, which can lead to "
            "unnecessary confrontations that decrease business productivity.\n"
            "Controlling one's tone goes along with self-control, a soft skill that allows one to know how they wish to reply to a "
            "terse business message (for instance) versus the most effective manner for replying. Essentially, keeping the tone "
            "positive or neutral is best, as the tone of a written message - or of one's voice - is always picked up by the "
            "receiver, and can alter how the message is received and/or understood.\n"
            "Additionally, while it is acceptable to be honest and open, tact - and professional maturity - means knowing when it is "
            "inappropriate to speak up, and when it is crucial to. Tact also means knowing that being completely honest does not "
            "equate with being rude or negative - it is possible to be completely honest and open with one's thoughts and feelings "
            "while still remaining polite and respectful.\n\n"
            "8. Do Not Interrupt Others\n"
            "Allowing others to speak is important for the creation of a civil, effective working environment. Interrupting others "
            "results in misunderstandings and unnecessary conflicts and a breakdown in workplace communications, which only hinders "
            "corporate progress and creates problems. Interrupting others not only shows a lack of respect, but does not allow the "
            "listener to fully grasp what is being said, which often results in incorrect assumptions being made.\n\n"
            "9. Respect Privacy And Confidentiality\n"
            "Most businesses should include a clause in their code of ethics defining what is appropriate when it comes to "
            "honouring client and employee confidentiality and privacy. This can have a wide range of implications, including "
            "minimising workplace gossip, and mitigating toxic conversations about the private lives of clients and/or personnel.\n\n"
            "10. Accept Responsibility\n"
            "As noted before, a core tenet within any ethical communication framework is taking responsibility for the actions "
            "that result from one's words, whether it be good or bad. This includes both short term and long term consequences of "
            "one's communications. Owning one's words reinforces the importance of being conscientious about ethical communication.\n\n"
            "Candidate's Signature: ______________________   Date: ____________"
        ),
    },
    {
        "key": "checklist",
        "title": "Documents to be Submitted by You",
        "short_title": "Doc Checklist",
        "description": "Onboarding document submission checklist (Annexure-I) for the intern.",
        "default_body": (
            "DOCUMENTS TO BE SUBMITTED BY YOU\n"
            "Candidate: {intern_name}\n"
            "Date: {date}\n\n"
            "[ ] Acceptance of Job Offer (via email)\n"
            "[ ] Non Disclosure Agreement\n"
            "[ ] Educational Qualification Certificates (copy / original to be verified) as applicable\n"
            "[ ] A copy of Resume\n"
            "[ ] Copy of UIDAI (to be verified with original / UIDAI website)\n"
            "[ ] Copy of PAN (to be verified with original / e-portal)\n"
            "[ ] 3 Passport Size Photographs\n"
            "[ ] Last Three Months Salary Slip (To be verified with original) (If Applicable)\n"
            "[ ] Experience Letter / Previous Internship Letter\n"
            "[ ] Relieving Letter from previous organisation (If Applicable)\n"
            "[ ] Letter of Recommendation (If Any)\n"
            "[ ] Professional Certifications (If Any)\n"
            "[ ] Medical Fitness (Including mention of allergies / treatment(s) If any)\n"
            "[ ] Permanent and Temporary Address Proof\n"
            "[ ] Banking Details from Active Account (Cancelled Cheque)\n"
            "[ ] PF Account Details (If Any / If Applicable)\n"
            "[ ] Copy of Valid Driving License (For Travelling Allowance)\n"
            "[ ] Disability Certificate (If applicable)\n"
            "[ ] Copy of Provisional Degree & Mark sheet (to be verified with original)\n"
            "[ ] Copy of X, XII Mark sheet and Certificate\n"
            "[ ] Copy of Identity Card issued by your institution\n"
            "[ ] Police Verification\n\n"
            "*Please send all applicable documents along with emergency contact details."
        ),
    },
]

ONBOARDING_DOC_MAP: dict[str, dict[str, str]] = {
    doc["key"]: doc for doc in ONBOARDING_DOC_TEMPLATES
}

JOINING_POSTER_URL = "/static/img/f13-joining-poster.jpg"


_LEGACY_SUMMARY_MARKERS: dict[str, str] = {
    "offer_letter": "Please review the enclosed onboarding documents:",
    "terms": "1. Employee Screening: Internship is subject to accuracy",
    "nda": "1. Confidential Information: Covers non-public business plans",
    "notice": "NOTICE — COMPANY POLICIES & CODE OF CONDUCT",
    "checklist": "[ ] Acceptance of Internship/Job Offer (via email)",
}


def upgrade_legacy_doc_body(key: str, body: str, intern_name: str = "") -> tuple[str, bool]:
    """If body is from the legacy short summary, upgrade it to the full PDF master text."""
    marker = _LEGACY_SUMMARY_MARKERS.get(key)
    if marker and marker in (body or ""):
        return render_master_doc(key, intern_name=intern_name), False
    return body, True


def render_master_doc(
    key: str,
    intern_name: str = "",
    today_str: str = "",
    offer_details: dict[str, str] | None = None,
) -> str:
    """Return a fresh sending-copy draft from the read-only master template."""
    tmpl = ONBOARDING_DOC_MAP.get(key)
    if not tmpl:
        return ""
    name_val = (intern_name or "").strip() or "[Intern Name]"
    date_val = today_str or date.today().strftime("%d %B, %Y")
    details = offer_details or {}
    return tmpl["default_body"].format(
        intern_name=name_val,
        address=details.get("address") or "[Address]",
        date=date_val,
        role=details.get("role") or "[Role]",
        start_date=details.get("start_date") or "[Start Date]",
        hours=details.get("hours") or "Flexible",
        work_mode=details.get("work_mode") or "Remote",
        comp_monthly=details.get("comp_monthly") or "[Monthly INR]",
        comp_annual=details.get("comp_annual") or "[Annual INR]",
        job_type=details.get("job_type") or "Full-time",
        annual_leaves=details.get("annual_leaves") or "0 Paid, 0 Unpaid",
        notice_days=details.get("notice_days") or "30",
    )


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
        raw_edit = (edited_bodies.get(key) or "").replace("\r\n", "\n").strip()
        final_body = raw_edit if raw_edit else master_text
        is_edited = bool(raw_edit and raw_edit != master_text.replace("\r\n", "\n").strip())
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


def build_onboarding_doc_pdf(
    *,
    doc_key: str,
    banner_title: str,
    intern_name: str,
    parsed_blocks: list[dict[str, str]],
    is_letterhead: bool = True,
    signature: dict[str, Any] | None = None,
) -> bytes:
    """Render an onboarding document (with candidate signature if signed) to PDF bytes."""
    import base64
    import html as html_mod
    from io import BytesIO
    from pathlib import Path

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Image as RLImage
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=(36 * mm if is_letterhead else 16 * mm),
        bottomMargin=16 * mm,
        title=banner_title or doc_key,
    )

    styles = getSampleStyleSheet()
    teal = colors.HexColor("#408d93")
    dark = colors.HexColor("#0f242b")
    ink = colors.HexColor("#1e293b")
    muted = colors.HexColor("#64748b")

    s_banner = ParagraphStyle("f13_banner", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=12.5, leading=16, textColor=dark, alignment=TA_CENTER, spaceBefore=2, spaceAfter=10)
    s_date = ParagraphStyle("f13_date", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=9.5, leading=13, textColor=ink, alignment=TA_RIGHT, spaceAfter=6)
    s_heading = ParagraphStyle("f13_hd", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=10.5, leading=14, textColor=dark, spaceBefore=6, spaceAfter=4)
    s_para = ParagraphStyle("f13_p", parent=styles["Normal"], fontName="Helvetica", fontSize=9.5, leading=14, textColor=ink, alignment=TA_LEFT, spaceAfter=4)
    s_kv = ParagraphStyle("f13_kv", parent=s_para, spaceAfter=3)
    s_bullet = ParagraphStyle("f13_bul", parent=s_para, leftIndent=14, firstLineIndent=-8, spaceAfter=3)
    s_sig = ParagraphStyle("f13_sig", parent=styles["Normal"], fontName="Helvetica", fontSize=9, leading=12.5, textColor=ink)

    static_img_dir = Path(__file__).resolve().parent / "static" / "img"

    def _draw_letterhead(canvas_obj: Any, _doc_obj: Any) -> None:
        if not is_letterhead:
            return
        canvas_obj.saveState()
        page_w, page_h = A4
        logo_path = static_img_dir / "f13-logo.png"
        if logo_path.exists():
            canvas_obj.drawImage(
                str(logo_path),
                18 * mm,
                page_h - 24 * mm,
                width=36 * mm,
                height=13 * mm,
                preserveAspectRatio=True,
                mask="auto",
            )
        else:
            canvas_obj.setFont("Helvetica-Bold", 11)
            canvas_obj.setFillColor(dark)
            canvas_obj.drawString(18 * mm, page_h - 18 * mm, "F13 TECHNOLOGIES")

        right_x = page_w - 18 * mm
        canvas_obj.setFont("Helvetica-Bold", 9.5)
        canvas_obj.setFillColor(teal)
        canvas_obj.drawRightString(right_x, page_h - 13 * mm, "FXIII ENHANCE PRIVATE LIMITED")
        canvas_obj.setFont("Helvetica", 7.8)
        canvas_obj.setFillColor(muted)
        canvas_obj.drawRightString(right_x, page_h - 17 * mm, "Regd. Add: 47, Rao Harnath Marg, Kapashera, New Delhi-110037")
        canvas_obj.drawRightString(right_x, page_h - 20.5 * mm, "CIN: U72900DL2018PTC337917 | GSTIN: 07AADCF4775B1ZS")
        canvas_obj.drawRightString(right_x, page_h - 24 * mm, "Website: www.f13.tech | Email: info@f13.tech")

        canvas_obj.setStrokeColor(teal)
        canvas_obj.setLineWidth(0.75)
        canvas_obj.line(18 * mm, page_h - 29 * mm, right_x, page_h - 29 * mm)
        canvas_obj.restoreState()

    story: list[Any] = []
    story.append(Paragraph(html_mod.escape(banner_title or doc_key), s_banner))

    for blk in parsed_blocks:
        kind = blk.get("kind", "para")
        if kind == "spacer":
            story.append(Spacer(1, 5))
        elif kind == "date_right":
            story.append(Paragraph(html_mod.escape(blk.get("text", "")), s_date))
        elif kind == "heading":
            story.append(Paragraph(html_mod.escape(blk.get("text", "")), s_heading))
        elif kind == "kv":
            k = html_mod.escape(blk.get("key", ""))
            v = html_mod.escape(blk.get("val", ""))
            story.append(Paragraph(f"<b>{k}:</b> {v}", s_kv))
        elif kind == "bullet":
            story.append(Paragraph(f"&bull; {html_mod.escape(blk.get('text', ''))}", s_bullet))
        elif kind == "check":
            story.append(Paragraph(f"&#9744; {html_mod.escape(blk.get('text', ''))}", s_bullet))
        else:
            story.append(Paragraph(html_mod.escape(blk.get("text", "")), s_para))

    story.append(Spacer(1, 14))

    left_sig: list[Any] = []
    auth_sig_path = static_img_dir / "authorised-sign.png"
    if auth_sig_path.exists():
        left_sig.append(RLImage(str(auth_sig_path), width=50 * mm, height=19 * mm, kind="proportional"))
    else:
        left_sig.append(Spacer(1, 18))
    left_sig.append(Paragraph("<b>Authorised Signatory</b><br/>FXIII ENHANCE PVT LTD", s_sig))

    right_sig: list[Any] = []
    sig_data = str((signature or {}).get("signature_data") or "")
    if sig_data.startswith("data:image/") and "," in sig_data:
        try:
            raw_img = base64.b64decode(sig_data.split(",", 1)[1])
            right_sig.append(RLImage(BytesIO(raw_img), width=42 * mm, height=15 * mm, kind="proportional"))
        except Exception:
            right_sig.append(Spacer(1, 18))
    else:
        right_sig.append(Spacer(1, 18))

    signed_name = str((signature or {}).get("signed_name") or intern_name or "").strip()
    signed_at = str((signature or {}).get("signed_at") or "").strip()[:10]
    right_lines = ["<b>Candidate's Signature</b>"]
    if signed_name:
        right_lines.append(html_mod.escape(signed_name))
    if signed_at:
        right_lines.append(f"<font color='#64748b'>Signed on {html_mod.escape(signed_at)}</font>")
    right_sig.append(Paragraph("<br/>".join(right_lines), s_sig))

    sig_table = Table([[left_sig, right_sig]], colWidths=[87 * mm, 87 * mm])
    sig_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(sig_table)

    if doc_key == "offer_letter":
        seal_path = static_img_dir / "f13-seal.png"
        qr_path = static_img_dir / "f13-qr.png"
        marks_row: list[Any] = []
        col_widths: list[Any] = []
        if seal_path.exists():
            marks_row.append(RLImage(str(seal_path), width=26 * mm, height=26 * mm, kind="proportional"))
            col_widths.append(28 * mm)
        if qr_path.exists():
            marks_row.append(RLImage(str(qr_path), width=18 * mm, height=18 * mm, kind="proportional"))
            col_widths.append(20 * mm)
        if marks_row:
            used_w = sum(col_widths)
            marks_row.append(Spacer(1, 1))
            col_widths.append(174 * mm - used_w)
            story.append(Spacer(1, 10))
            marks_tbl = Table([marks_row], colWidths=col_widths)
            marks_tbl.setStyle(TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]))
            story.append(marks_tbl)

    doc.build(story, onFirstPage=_draw_letterhead, onLaterPages=_draw_letterhead)
    return buf.getvalue()
