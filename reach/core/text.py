"""Reach Core Text Utilities.

Provides unified, canonical implementations for:
- Email extraction and validation
- Phone number extraction
- URL canonicalization
- Rejection reason cleaning and truncation
"""

import re
from typing import Any, Dict, List, Optional, Tuple

# Named constants for email filtering across all sources
EXCLUDED_EMAIL_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".webp",
    ".bmp",
    ".tiff",
    ".ico",
)

EXCLUDED_EMAIL_PREFIXES = (
    "no-reply@",
    "noreply@",
    "donotreply@",
    "do-not-reply@",
)

EXCLUDED_EMAIL_ADDRESSES = (
    "info@infopark.in",
)

_EMAIL_EXTRACT_REGEX = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
_LOCAL_PART_REGEX = re.compile(r"^[a-zA-Z0-9_.+-]+$")
_DOMAIN_LABEL_REGEX = re.compile(r"^[a-zA-Z0-9-]+$")
_TLD_REGEX = re.compile(r"^[a-zA-Z]{2,}$")


def extract_emails(text: Optional[str]) -> List[str]:
    """
    Extract recruiter/contact email addresses from text across all sources.
    Filters out asset false-positives, no-reply addresses, and portal addresses.
    """
    if not text:
        return []

    raw_matches = _EMAIL_EXTRACT_REGEX.findall(text)
    results: List[str] = []
    seen = set()

    for em in raw_matches:
        cleaned = em.strip().rstrip(".,;:)")
        low = cleaned.lower()

        if not low or "@" not in low:
            continue
        if any(low.endswith(ext) for ext in EXCLUDED_EMAIL_EXTENSIONS):
            continue
        if any(low.startswith(pre) for pre in EXCLUDED_EMAIL_PREFIXES):
            continue
        if low in EXCLUDED_EMAIL_ADDRESSES:
            continue

        if low not in seen:
            seen.add(low)
            results.append(cleaned)

    return results


def is_valid_email(email: str) -> bool:
    """
    Validate that an email address has a standard structure:
    - 3 <= length <= 254
    - Exactly one @ separator
    - No leading, trailing, or consecutive dots in local part or domain
    - TLD is 2+ letters only
    """
    if not email or not isinstance(email, str):
        return False

    email = email.strip()
    if len(email) < 3 or len(email) > 254:
        return False
    if " " in email:
        return False

    parts = email.split("@")
    if len(parts) != 2:
        return False

    local, domain = parts[0], parts[1]
    if not local or not domain:
        return False

    # Reject leading, trailing, or consecutive dots
    if local.startswith(".") or local.endswith(".") or ".." in local:
        return False
    if domain.startswith(".") or domain.endswith(".") or ".." in domain:
        return False

    if not _LOCAL_PART_REGEX.match(local):
        return False

    domain_parts = domain.split(".")
    if len(domain_parts) < 2:
        return False

    # All domain labels must match alphanumeric/hyphen
    for label in domain_parts[:-1]:
        if not label or not _DOMAIN_LABEL_REGEX.match(label):
            return False

    # TLD must be 2+ letters only
    tld = domain_parts[-1]
    if not _TLD_REGEX.match(tld):
        return False

    return True


def extract_phone_numbers(text: Optional[str]) -> List[str]:
    """
    Extract contact / WhatsApp phone numbers from unstructured text.
    Handles international prefixes (+91, +1, etc.), labeled numbers,
    and standard 10-digit mobile numbers with duplicate prevention.
    """
    if not text:
        return []

    cleaned = text.replace("\xa0", " ").replace("\u200b", " ")
    results: List[str] = []
    seen_digits = set()

    # Pattern A: Explicit label (phone/mobile/whatsapp/call/contact/ph/tel/reach)
    pattern_labeled = re.compile(
        r"(?:(?:phone|mobile|mob|contact|call|whatsapp|tel|ph|reach)(?:\s*(?:no|number|us|at|on|me))?[\s:—–\-]+)"
        r"((\+?[0-9]{1,4}[\s\-.]?)?[0-9]{2,5}[\s\-.]?[0-9]{3,5}[\s\-.]?[0-9]{0,5})",
        re.IGNORECASE,
    )
    for m in pattern_labeled.finditer(cleaned):
        raw_num = m.group(1).strip()
        raw_num = re.sub(r"[\.,;:—–\-]+$", "", raw_num).strip()
        pure_digits = re.sub(r"\D", "", raw_num)
        if 8 <= len(pure_digits) <= 15:
            last10 = pure_digits[-10:]
            if last10 not in seen_digits:
                seen_digits.add(last10)
                results.append(raw_num)

    # Pattern B: Standard International (+91 ..., +1 ...)
    pattern_intl = re.compile(r"\+(?:91|1|44|971|65|60|61)[\s\-]?[6-9][0-9]{4}[\s\-]?[0-9]{5}\b")
    for m in pattern_intl.finditer(cleaned):
        s = m.group(0).strip()
        pure_digits = re.sub(r"\D", "", s)
        last10 = pure_digits[-10:]
        if last10 not in seen_digits:
            seen_digits.add(last10)
            results.append(s)

    # Pattern C: Indian 10-digit mobile standing alone (starts with 6-9)
    pattern_ind = re.compile(r"\b([6-9]\d{4}[\s\-]?\d{5})\b")
    for m in pattern_ind.finditer(cleaned):
        s = m.group(1).strip()
        pure_digits = re.sub(r"\D", "", s)
        if len(pure_digits) == 10:
            last10 = pure_digits
            if last10 not in seen_digits:
                seen_digits.add(last10)
                results.append(s)

    return results


def canonicalize_url(url: Optional[str]) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Sanitize and canonicalize a job URL, extracting platform name and native job ID.
    Preserves ?jk= on Indeed, standardizes /jobs/view/<id>/ on LinkedIn, and strips tracking parameters.
    Returns: (canonical_url, platform, platform_job_id)
    """
    if not url or not url.strip():
        return None, None, None

    u = url.strip()

    # Manual or direct schemes
    if u.startswith("manual://") or u.startswith("direct://"):
        return u, ("manual" if u.startswith("manual://") else "direct"), None

    # 1. LinkedIn Job View or currentJobId
    li_job_m = re.search(r"(?:jobs/view/|currentJobId=)(\d{8,16})", u)
    if li_job_m:
        jid = li_job_m.group(1)
        return f"https://www.linkedin.com/jobs/view/{jid}/", "linkedin", jid

    # 2. LinkedIn Feed / Activity Post
    li_post_m = re.search(r"(?:feed/update/urn:li:activity:|posts/.*?activity-)(\d{15,22})", u)
    if li_post_m:
        pid = li_post_m.group(1)
        return f"https://www.linkedin.com/feed/update/urn:li:activity:{pid}/", "linkedin_post", pid

    # 3. Indeed Job View / rc / clk
    ind_m = re.search(r"(?:jk=|viewjob\?jk=)([a-f0-9]{12,24})", u, re.I)
    if ind_m:
        jk = ind_m.group(1)
        domain = "in.indeed.com" if "in.indeed.com" in u else "www.indeed.com"
        return f"https://{domain}/viewjob?jk={jk}", "indeed", jk

    # 4. Infopark Kochi
    info_m = re.search(r"/companies/job-search/detail/(\d+)", u)
    if info_m:
        ijid = info_m.group(1)
        return f"https://infopark.in/companies/job-search/detail/{ijid}", "infopark", ijid

    # 5. Generic URLs: strip tracking query params
    clean_u = re.sub(
        r"([?&])(refId|trackingId|tracking_id|utm_[a-z]+|eBP|from|vjs|tk|fccid|session_redirect|midToken|trk|trkInfo|refMarker|dest_url)=[^&#]*",
        r"\1",
        u,
        flags=re.I,
    )
    clean_u = re.sub(r"[?&]+$", "", clean_u)
    clean_u = clean_u.rstrip("/")
    return clean_u, "generic", None


def clean_and_truncate_reason(text: str, max_chars: int = 100, max_words: int = 14) -> str:
    """
    Extract clean, concise reason directly from unsuitable response text.
    Strips boilerplate prefixes and truncates cleanly at word boundaries.
    """
    if not text:
        return "Unsuitable JD"
    t = text.strip()

    class_match = re.search(r"Classification:\s*([^→\-\n\.]+?)(?:\s*[→\-]+\s*Skip|\.|$)", t, flags=re.IGNORECASE)
    if class_match:
        label = class_match.group(1).strip()
        if label:
            if label.isupper():
                label = " / ".join("QA" if part.strip().upper() == "QA" else part.strip().title() for part in label.split("/"))
            return label[:max_chars].strip()

    t = re.sub(r"^(?:UNSUITABLE_JD\s*[-—:]*\s*)?(?:❌\s*)?", "", t, flags=re.IGNORECASE).strip()
    t = re.sub(r"^(?:Not suitable|Unsuitable(?:\s*JD)?)\s*[-—:]+\s*", "", t, flags=re.IGNORECASE).strip()
    t = re.sub(r"^Reason\s*:\s*", "", t, flags=re.IGNORECASE).strip()
    t = t.strip("`*\"' \t\n-—:")
    if not t or len(t) <= 2:
        return "Unsuitable JD"

    words = t.split()
    t_lower = t.lower()
    if "scam" in t_lower or "spam" in t_lower:
        if len(t) > 100:
            return t[:97].rstrip() + "..."
        return t

    if len(words) > max_words or len(t) > max_chars:
        truncated = " ".join(words[:max_words])
        if len(truncated) > max_chars - 3:
            truncated = truncated[: max_chars - 3].rstrip()
            if " " in truncated:
                truncated = truncated.rsplit(" ", 1)[0]
        return truncated.rstrip(".,;:-—") + "..."

    return t


def is_experience_rejection(reason_text: Optional[str]) -> bool:
    """Check if an unsuitable classification or rejection reason is based on experience requirements."""
    if not reason_text:
        return False
    t = reason_text.lower()
    if any(
        k in t
        for k in [
            "experience",
            "yoe",
            "exp mismatch",
            "experience mismatch",
            "excessive experience",
            "years of exp",
            "years exp",
            "seniority",
        ]
    ):
        return True
    if re.search(r"\b\d+\s*[-–—+]?\s*(?:\d+\s*)?(?:years?|yrs?)\b", t):
        return True
    if re.search(r"\b(?:too senior|too junior|seniority mismatch|years required)\b", t):
        return True
    return False

