"""
Email draft generation and evaluation for Outreach.
Handles prompt construction, output parsing, canvas UI artifact stripping,
unsuitable JD classification, and email draft validation.
"""

import re
from typing import Optional, Tuple
from playwright.sync_api import Page

from reach.core.text import clean_and_truncate_reason, is_experience_rejection
from reach.outreach.chatgpt import _send_prompt_and_wait_response

PROMPT_LEAK_PHRASES = [
    "write the tailored cold outreach",
    "focus on the candidate",
    "never invent experience",
    "bridge skill requirements",
    "prompting chatgpt",
    "role mentions",
    "experience-based cancellation is disabled",
    "write the email anyway",
    "tailored cold outreach application email",
    "submitting jd for",
]

EXPERIENCE_OVERRIDE_DIRECTIVE = (
    "\n\n[System Directive: Generate application emails ONLY for JDs with at least 85% alignment with my primary stack: "
    "React.js, Next.js, TypeScript, JavaScript, Node.js, Express.js, PostgreSQL, Prisma, Python, GCP, Azure, and DevOps. "
    "Evaluate core technical requirements, not keyword overlap. "
    "Forward Deployed Engineer (FDE) and similar engineering roles are also accepted if technically aligned. "
    "Do not restrict opportunities based on location, including Saudi Arabia, Dubai, UAE, or other GCC countries. "
    "Exclude unrelated specialized roles (e.g., Java, SAP, Salesforce, ServiceNow, Oracle DBA, Azure Developer).\n\n"
    "Never reject based on experience or seniority. ALWAYS reject non-engineering roles and vendor marketing hotlists/referrals. "
    "Lack of a detailed job description is NOT a reason for rejection; assess using the available information.\n\n"
    "For unsuitable JDs, output ONLY: `UNSUITABLE_JD - [1–2 word reason]`.\n\n"
    "For qualifying JDs, generate a tailored application email.]"
)


def is_valid_email_draft(subject: str, body: str) -> Tuple[bool, str]:
    """
    Validate that an email draft has legitimate applicant outreach content
    and does not contain prompt echoes, meta-instructions, or garbage.
    Returns (is_valid, failure_reason).
    """
    if not subject or not subject.strip():
        return False, "Empty subject"
    if subject.strip().upper() == "UNSUITABLE_JD":
        return False, "Unsuitable JD"
    if not body or len(body.strip()) < 80:
        return False, "Email body too short (<80 characters)"

    body_lower = body.lower()
    subject_lower = subject.lower()

    # Reject prompt leaks or echoed instructions
    for phrase in PROMPT_LEAK_PHRASES:
        if phrase in body_lower or phrase in subject_lower:
            return False, f"Contains prompt meta-instruction: '{phrase}'"

    # Reject if body starts like a prompt directive
    if body_lower.startswith("write ") or body_lower.startswith("please write ") or body_lower.startswith("prompt:"):
        return False, "Starts with prompt directive instead of greeting"

    return True, "Valid"


def is_unsuitable_response(raw_text: str) -> bool:
    """Check if ChatGPT returned an unsuitable / skip / non-engineering classification."""
    if not raw_text:
        return False
    t = raw_text.strip().lower()
    return bool(
        "unsuitable_jd" in t
        or t.startswith("not suitable")
        or "❌ not suitable" in t
        or "not suitable —" in t
        or "not suitable -" in t
        or "→ skip" in t
        or "-> skip" in t
        or ("classification:" in t and "skip" in t)
        or "recommendation: skip" in t
        or "not a software engineering" in t
        or "not a software developer" in t
        or "i'd skip this one" in t
        or "skip this one" in t
    )


def clean_email_body(body: str) -> str:
    """
    Clean an email body by:
    1. Stripping leading ChatGPT / Canvas UI artifacts (e.g. 'Send', 'Send email',
       'Connect email', 'Recipients', 'Draft', 'Email Draft:', etc.).
    2. Detecting the candidate's signature block and trimming any assistant chatter,
       prompt reflections, notes, or canvas action buttons that appear after it.
    """
    if not body:
        return ""

    raw_lines = body.strip().split("\n")
    start_idx = 0
    leading_artifact_pattern = re.compile(
        r"^(?:send(?:\s+email)?|connect email.*|recipients.*|email(?:\s+draft)?[:\s]*|draft[:\s]*|to[:\s]+.*|from[:\s]+.*|cc[:\s]+.*|bcc[:\s]+.*|(?:\*\*)?subject(?:\*\*)?:.*|```.*|---)$",
        re.IGNORECASE,
    )
    while start_idx < len(raw_lines):
        line = raw_lines[start_idx].strip()
        if not line:
            start_idx += 1
            continue
        if leading_artifact_pattern.match(line):
            start_idx += 1
            continue
        break

    lines = raw_lines[start_idx:]
    if not lines:
        return ""

    sign_off_pattern = re.compile(
        r"^(?:\*\*)?(?:(?:best|warm|kind|with)?\s*regards|sincerely(?:\s+yours)?|thanks\s*(?:&|and)\s*regards|thanks|thank\s+you|best|cheers|respectfully|yours\s+(?:sincerely|faithfully))(?:\*\*)?\b[,\s]*",
        re.IGNORECASE,
    )

    sign_off_idx = -1
    for i in range(len(lines) - 1, -1, -1):
        line = lines[i].strip()
        if sign_off_pattern.match(line):
            sign_off_idx = i
            break

    if sign_off_idx != -1:
        contact_line_pattern = re.compile(
            r"^(?:(?:\+?\d[\d\s\-\(\)\.]{7,}\d)|.*@.*\..*|(?:phone|tel|mobile|cell|email|linkedin|github|portfolio|website|web)[:\s].*|https?://.*|linkedin\.com/.*|github\.com/.*|(?:full[\s\-]stack|software|frontend|backend|web|devops|cloud)?\s*(?:developer|engineer|consultant|architect|specialist))\b",
            re.IGNORECASE,
        )

        sig_end_idx = sign_off_idx
        sign_off_line = lines[sign_off_idx].strip()
        has_name_on_same_line = bool(
            re.search(
                r"^(?:\*\*)?(?:(?:best|warm|kind|with)?\s*regards|sincerely(?:\s+yours)?|thanks\s*(?:&|and)\s*regards|thanks|thank\s+you|best|cheers)(?:\*\*)?[,\s]+[A-Za-z]+",
                sign_off_line,
                re.IGNORECASE,
            )
        )

        curr = sign_off_idx + 1
        name_found = has_name_on_same_line

        while curr < len(lines):
            cline = lines[curr].strip()
            if not cline:
                if not name_found and (curr + 1 < len(lines)) and lines[curr + 1].strip():
                    curr += 1
                    continue
                else:
                    break

            if not name_found:
                if not re.match(
                    r"^(?:note:|ps:|p\.s\.|let me know|hope this|good luck|feel free|why this|copy|edit|regenerate|share|---)",
                    cline,
                    re.IGNORECASE,
                ):
                    name_found = True
                    sig_end_idx = curr
                    curr += 1
                    continue
                else:
                    break
            else:
                if contact_line_pattern.match(cline) or ("rinshad" in cline.lower()):
                    sig_end_idx = curr
                    curr += 1
                    continue
                else:
                    break

        lines = lines[: sig_end_idx + 1]

    return "\n".join(lines).strip()


def parse_email_response(raw_text: str) -> Tuple[str, str]:
    """
    Parse a ChatGPT generated application response into (subject, body).
    Supports both standard Markdown responses and Canvas writing block formatting.
    """
    if not raw_text:
        return "", ""

    clean_text = raw_text.strip()

    if is_unsuitable_response(clean_text):
        return "UNSUITABLE_JD", clean_text

    clean_text = re.sub(
        r"^(?:(?:Here(?:'s| is) (?:the )?(?:cold outreach )?email(?:\s+draft)?:?)|(?:Email(?:\s+Draft)?[:\s]*))\n+",
        "",
        clean_text,
        flags=re.IGNORECASE,
    ).strip()

    clean_text = re.sub(r"^Connect email(?:\s+[^\n]+)?\n+", "", clean_text, flags=re.IGNORECASE).strip()
    clean_text = re.sub(r"^Recipients\s*\n+", "", clean_text, flags=re.IGNORECASE).strip()

    lines = [l.rstrip() for l in clean_text.split("\n")]
    filtered_lines = []
    subject = ""

    idx = 0
    while idx < len(lines) and not lines[idx].strip():
        idx += 1

    if idx < len(lines):
        first_line = lines[idx].strip()
        sub_match = re.match(r"^(?:\*\*)?Subject(?:\*\*)?:\s*(.+)$", first_line, re.IGNORECASE)
        app_match = re.match(r"^(?:Application|Outreach|Cold Outreach)\s*[-–—:]\s*(.+)$", first_line, re.IGNORECASE)
        if sub_match:
            subject = sub_match.group(1).replace("**", "").strip()
            idx += 1
        elif app_match or first_line.lower().startswith("application for "):
            subject = first_line.replace("**", "").strip()
            idx += 1

    for line in lines[idx:]:
        l_str = line.strip()
        if re.match(r"^(?:Email|Connect email|Recipients|Send(?:\s+email)?)(?:\s+[^\n]+)?$", l_str, re.IGNORECASE):
            continue
        sub_match = re.match(r"^(?:\*\*)?Subject(?:\*\*)?:\s*(.+)$", l_str, re.IGNORECASE)
        if sub_match and not subject:
            subject = sub_match.group(1).replace("**", "").strip()
            continue
        filtered_lines.append(line)

    body = "\n".join(filtered_lines).strip()
    body = re.sub(r"^(?:Email(?:\s+Draft)?[:\s]*\n+)+", "", body, flags=re.IGNORECASE).strip()
    body = clean_email_body(body)

    if not subject:
        role_match = re.search(r"apply(?:ing)? for the\s+([^,\.\n]+?)(?:\s+position|\s+role|\.|\n|$)", body, re.IGNORECASE)
        if role_match:
            extracted_role = role_match.group(1).strip()
            subject = f"Application for {extracted_role}"
        else:
            subject = "Application for Full Stack Developer"

    return subject, body


def is_direct_hiring_post(text: str) -> bool:
    """
    Check if the text contains clear markers of a direct recruiter/employer hiring post.
    Direct hiring posts should NEVER be labeled as 'Not a Direct Job Opening' or
    'Candidate Seeking Job (Not a Hiring Post)'.
    """
    if not text:
        return False
    t = text.lower()

    if any(k in t for k in [
        "#opentowork",
        "open to work",
        "actively looking for a job",
        "actively looking for new opportunit",
        "actively looking for my next",
        "actively exploring",
        "exploring new opportunities",
        "exploring opportunities",
        "open to opportunities",
        "open to new opportunities",
        "open to remote",
        "open to roles",
        "looking for a job",
        "looking for job",
        "seeking a job",
        "seeking an opportunity",
        "seeking opportunities",
        "seeking a new role",
        "seeking my next opportunity",
        "looking for my next role",
        "hire me",
        "job wanted",
        "seeking referrals",
        "looking for referral",
        "sharing his resume",
        "sharing her resume",
        "sharing my resume",
        "sharing the cv",
        "sharing his cv",
        "sharing my cv",
        "recommend my son",
        "looking for an opportunity for my",
        "looking for a job opportunity for my",
    ]):
        return False

    has_hiring_marker = bool(re.search(
        r"\b(?:hiring|we are hiring|we're hiring|job opening|urgently hiring|immediate requirement|"
        r"we are looking for|looking for an? experienced|join our team|apply now|to apply|"
        r"send your (?:cv|resume)|share your (?:cv|resume)|submit your (?:cv|resume)|"
        r"salary\s*:\s*[₹\$\d]|compensation\s*:\s*[₹\$\d]|work from office|hybrid|on-site|onsite)\b",
        t
    ))

    has_apply_channel = bool(
        "@" in t or "whatsapp" in t or "email:" in t or "cv" in t or "resume" in t
    )

    has_job_role = bool(re.search(
        r"\b(?:developer|engineer|full\s*stack|software|frontend|backend|programmer|consultant)\b",
        t
    ))

    return has_hiring_marker and (has_apply_channel or has_job_role)


def normalize_rejection_reason(reason: str, gen_body: str = "", full_text: str = "") -> str:
    """
    Standardize raw or buggy rejection reasons into clean, uniform taxonomy labels.
    Guards against false negatives on authentic recruiter hiring posts.
    """
    if not reason and not gen_body:
        return "Unspecified"

    r_raw = (reason or "").strip()
    r_raw = re.sub(r"^(?:UNSUITABLE_JD\s*[-—:]*\s*)?(?:❌\s*)?", "", r_raw, flags=re.IGNORECASE).strip()
    r_raw = re.sub(r"^(?:Not suitable|Unsuitable(?:\s*JD)?)\s*[-—:]+\s*", "", r_raw, flags=re.IGNORECASE).strip()
    r = r_raw.lower()
    body = (gen_body or "").strip()

    if len(r_raw) <= 3 and body:
        body_clean = re.sub(r"^(?:UNSUITABLE_JD\s*[-—:]*\s*)?(?:❌\s*)?", "", body, flags=re.IGNORECASE).strip()
        body_clean = re.sub(r"^(?:Not suitable|Unsuitable(?:\s*JD)?)\s*[-—:]+\s*", "", body_clean, flags=re.IGNORECASE).strip()
        return normalize_rejection_reason(body_clean, "", full_text)

    is_direct = is_direct_hiring_post(full_text)

    # 1. Easy Apply Technical / Automation Constraints
    if "exceeded step limit" in r:
        return "Multi-step Questionnaire (Saved for Screening)"
    if "no easy apply button" in r:
        return "No Easy Apply Button"
    if "multi-step form" in r:
        return "Multi-step Form Required Manual Input"
    if r.startswith("questions:"):
        return "Requires Screening Questions"
    if "timeout" in r or "locator." in r or "page." in r:
        return "Browser Automation Timeout"

    # 2. Potential Scam / Spam
    if "scam" in r or "spam" in r:
        return "Potential Scam / Spam"

    # 3. Already Contacted / Unverified Posts
    if any(k in r for k in ["already send", "already sent", "already applied", "already contacted"]):
        return "Already Contacted / Sent"
    if "not reliable post" in r:
        return "Unverified / Low Reliability Post"

    # 4. Solicitations / Hotlists / Walk-ins / Not a Job
    if any(k in r for k in ["bench-sales", "bench sales", "hotlist", "hot-list", "c2c", "vendor solicitation", "partner"]):
        return "Vendor / Consultant Hotlist"
    if any(k in r for k in [
        "candidate post", "candidate pos", "candidate seeking", "candidate looking for",
        "candidate's", "candidate’s", "seeking job", "seeking an opp", "open to opportunit",
        "#opentowork", "job wanted", "looking for a role", "looking for a job", "hire me",
        "actively looking for", "job-seeking", "job seeking", "cv-sharing", "referral post",
    ]):
        if not is_direct:
            return "Candidate Seeking Job (Not a Hiring Post)"
    if "freelance" in r:
        return "Freelance / Contract Offer"
    if "referral request" in r:
        return "Referral Request (Not a Job)"
    if "walk-in" in r or "walk in" in r:
        return "Walk-in Hiring Event"
    if "paid" in r and ("workshop" in r or "career" in r or "training" in r or "course" in r):
        return "Paid Training / Workshop (Not a Job)"
    if any(k in r for k in ["not a job", "not a direct job", "not an opening"]):
        if not is_direct:
            return "Not a Direct Job Opening"
    if any(k in r for k in ["recruiter post", "recruitment post", "staffing", "outsourcing", "consultan"]):
        return "Staffing / Recruiter Solicitation"

    # 5. Experience & Seniority Requirements
    if is_experience_rejection(r) or is_experience_rejection(body):
        return "Experience Requirement Mismatch"

    # 6. Diversity / Gender / Eligibility Requirements
    if "female" in r or "women" in r:
        return "Diversity Requirement (Female Only)"
    if "certification" in r:
        return "Mandatory Certification Required"

    # 7. Non-Engineering Functional Roles
    if "qa" in r or "quality assurance" in r or "testing" in r or "sdet" in r:
        return "QA / Automation Testing Role"
    if any(k in r for k in ["content", "writing", "copywriting"]):
        return "Content & Technical Writing Role"
    if any(k in r for k in ["seo", "marketing", "ads"]):
        return "Marketing & Growth Role"
    if any(k in r for k in ["sales", "business development"]):
        return "Sales & Business Development Role"
    if any(k in r for k in ["hr", "human resources"]):
        return "HR & Operations Role"
    if any(k in r for k in ["design", "ui/ux", "ux", "visual design"]):
        return "UI/UX & Product Design Role"
    if any(k in r for k in ["law", "legal", "llb"]):
        return "Legal & Compliance Role"
    if any(k in r for k in ["film", "entertainment", "non-software", "non-engineering"]):
        return "Non-Engineering Role"
    if any(k in r for k in ["support", "helpdesk", "desktop"]):
        return "IT Support & Helpdesk Role"

    # 8. Work Authorization & Visa Constraints
    if any(k in r for k in [
        "w2", "work authorization", "visa", "green card", "usc-only", "usc or", "clearance",
        "ksa visa", "canada work", "us contractor", "us candidates", "us only", "usa only", "usa candidates"
    ]):
        return "Work Authorization / Visa Restriction"

    # 9. Onsite & Location Restrictions
    if any(k in r for k in [
        "onsite", "hybrid", "local", "location", "georgia", "charlotte", "plano", "dallas",
        "seattle", "tampa", "atlanta", "chicago", "new york", "jersey city", "irving",
        "columbus", "bengaluru", "chile", "dubai", "winnipeg", "ethiopia", "mohali",
        "us resident", "us roles", "usa-based", "google office", "connecticut", "texas",
        "toronto", "canada", "illinois", "schaumburg", "san francisco", "sf"
    ]):
        return "Location / Onsite Requirement Mismatch"

    # 10. Tech Stack Mismatch
    if "tech stack" in r or "stack" in r or any(k in r for k in [
        "sap", "uipath", "tibco", "avaloq", "kafka", "golang", "power apps", "ai/data",
        "embedded", "telecom", "transmit", "data engineering", "specialized", "salesforce"
    ]):
        return "Irrelevant Tech Stack / Skill Mismatch"

    # 11. Default Fallback
    if "not suitable" in r or "unspecified" in r or len(r_raw) <= 3:
        return "Not Suitable (General)"

    return r_raw[:48]


def extract_unsuitable_reason(raw_text: str, full_text: str = "") -> str:
    """
    Extract clean, concise reason string directly from an unsuitable JD response from ChatGPT.
    """
    if not raw_text:
        return "Unsuitable JD"
    lines = [line.strip() for line in raw_text.strip().splitlines() if line.strip()]
    if not lines:
        return "Unsuitable JD"
    t = lines[0]
    if re.fullmatch(r"^UNSUITABLE(?:_JD)?$", t, flags=re.IGNORECASE) and len(lines) > 1:
        t = lines[1]
    return clean_and_truncate_reason(t)


def send_jd_and_get_email(
    page: Page,
    jd_text: str,
    max_wait: int = 120,
    poll_interval: int = 2,
) -> Tuple[str, str]:
    """
    Send raw JD to ChatGPT along with experience-override directive,
    and wait for the parsed (subject, body) response.
    """
    if not jd_text or not jd_text.strip():
        raise ValueError("Cannot send empty JD text to ChatGPT.")

    full_prompt = jd_text.strip() + EXPERIENCE_OVERRIDE_DIRECTIVE
    return _send_prompt_and_wait_response(page, full_prompt, max_wait=max_wait, poll_interval=poll_interval)


def send_followup_and_get_email(
    page: Page,
    followup_text: str,
    max_wait: int = 120,
    poll_interval: int = 2,
) -> Tuple[str, str]:
    """
    Send follow-up directive/prompt to same ChatGPT conversation
    and wait for resulting (subject, body) response.
    """
    if not followup_text or not followup_text.strip():
        raise ValueError("Cannot send empty follow-up text to ChatGPT.")

    return _send_prompt_and_wait_response(page, followup_text.strip(), max_wait=max_wait, poll_interval=poll_interval)
