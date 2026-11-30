from reach.core.text import (
    extract_emails,
    is_valid_email,
    extract_phone_numbers,
    canonicalize_url,
    clean_and_truncate_reason,
    EXCLUDED_EMAIL_EXTENSIONS,
    EXCLUDED_EMAIL_PREFIXES,
    EXCLUDED_EMAIL_ADDRESSES,
)

def test_is_valid_email():
    # Valid emails
    assert is_valid_email("recruiter@company.com") is True
    assert is_valid_email("first.last@domain.co.in") is True
    assert is_valid_email("dev+tag@sub.domain.org") is True
    assert is_valid_email("user@x.ai") is True
    
    # Invalid emails
    assert is_valid_email("") is False
    assert is_valid_email("not-an-email") is False
    assert is_valid_email("user@domain") is False  # No TLD
    assert is_valid_email("user@domain.c") is False  # TLD < 2 chars
    assert is_valid_email("user@domain.123") is False  # Numeric TLD rejected
    assert is_valid_email(".user@domain.com") is False  # Leading dot rejected
    assert is_valid_email("user.@domain.com") is False  # Trailing dot rejected
    assert is_valid_email("user..name@domain.com") is False  # Consecutive dots in local
    assert is_valid_email("user@domain..com") is False  # Consecutive dots in domain
    assert is_valid_email("user@domain.com.") is False  # Trailing dot in domain
    assert is_valid_email("user with space@domain.com") is False

def test_extract_emails():
    text = """
    Please contact hr@innovate.tech or recruiter@sub.domain.org.
    Do not contact no-reply@innovate.tech, noreply@sub.domain.org or info@infopark.in.
    Also ignore image assets like logo@2x.png and banner@3x.jpg.
    """
    emails = extract_emails(text)
    assert "hr@innovate.tech" in emails
    assert "recruiter@sub.domain.org" in emails
    assert "no-reply@innovate.tech" not in emails
    assert "noreply@sub.domain.org" not in emails
    assert "info@infopark.in" not in emails
    assert not any(e.endswith(".png") for e in emails)
    assert not any(e.endswith(".jpg") for e in emails)

def test_extract_phone_numbers():
    text = "Call me at +91 9876543210 or WhatsApp: +91 9123456789."
    phones = extract_phone_numbers(text)
    assert len(phones) == 2
    assert any("9876543210" in p for p in phones)
    assert any("9123456789" in p for p in phones)

def test_canonicalize_url():
    # Indeed: preserves ?jk=
    canon, plat, jid = canonicalize_url("https://www.indeed.com/viewjob?jk=af76c98d0fc61487&vjs=3&from=web")
    assert canon == "https://www.indeed.com/viewjob?jk=af76c98d0fc61487"
    assert plat == "indeed"
    assert jid == "af76c98d0fc61487"
    
    # LinkedIn Job
    canon_li, plat_li, jid_li = canonicalize_url("https://www.linkedin.com/jobs/view/4476018559/?refId=xyz&trackingId=123")
    assert canon_li == "https://www.linkedin.com/jobs/view/4476018559/"
    assert plat_li == "linkedin"
    assert jid_li == "4476018559"
    
    # Infopark
    canon_info, plat_info, jid_info = canonicalize_url("https://infopark.in/companies/job-search/detail/1234?from=search")
    assert canon_info == "https://infopark.in/companies/job-search/detail/1234"
    assert plat_info == "infopark"
    assert jid_info == "1234"
    
    # Idempotence
    for c in [canon, canon_li, canon_info]:
        c2, p2, j2 = canonicalize_url(c)
        assert c2 == c

def test_clean_and_truncate_reason():
    assert clean_and_truncate_reason("UNSUITABLE_JD - Java Specialized") == "Java Specialized"
    assert clean_and_truncate_reason("Classification: QA Engineer → Skip") == "QA Engineer"
    assert clean_and_truncate_reason("❌ Not suitable — Needs 10+ years") == "Needs 10+ years"
