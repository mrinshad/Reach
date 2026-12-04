import json
from pathlib import Path
import pytest

from reach.core.text import canonicalize_url as canonicalize_job_url, extract_phone_numbers
from reach.screening.job_seeker import is_job_seeker_post
from reach.screening.experience import extract_experience
from reach.screening.dismissed import is_protected_tech_role, is_circumstantial_reason
from reach.outreach.writer import parse_email_response, is_valid_email_draft
from reach.outreach.questions import clean_chatgpt_answer
from reach.apply.question_bank import match_option_to_answer

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"

@pytest.fixture(scope="module")
def fixture_data():
    with open(FIXTURES_DIR / "posts.json", "r", encoding="utf-8") as f:
        posts = json.load(f)
    with open(FIXTURES_DIR / "golden_logic.json", "r", encoding="utf-8") as f:
        golden = json.load(f)
    return posts, golden

def test_golden_pure_logic_on_sampled_posts(fixture_data):
    posts, golden = fixture_data
    golden_map = {g["id"]: g for g in golden["posts"]}
    
    for p in posts:
        pid = p["id"]
        assert pid in golden_map
        expected = golden_map[pid]
        
        text = p.get("full_text") or ""
        headline = p.get("author_headline") or ""
        url = p.get("post_url") or ""
        reason = p.get("rejection_reason") or ""
        
        # Experience and phones
        assert extract_phone_numbers(text) == expected["phones"]
        assert extract_experience(text) == expected["experience"]
        
        # Filtering & classification
        assert is_job_seeker_post(text) == expected["is_job_seeker"]
        assert is_protected_tech_role(headline) == expected["is_protected_tech_role"]
        circumstantial = is_circumstantial_reason(reason) if reason else False
        assert circumstantial == expected["is_circumstantial_reason"]
        
        # URL Canonicalization
        canon_url, plat, job_id = canonicalize_job_url(url)
        assert canon_url == expected["canonical_url"]
        assert plat == expected["platform"]
        assert job_id == expected["platform_job_id"]
        
        # Idempotence: running twice gives identical output
        if canon_url:
            canon_again, plat_again, job_id_again = canonicalize_job_url(canon_url)
            assert canon_again == canon_url
            assert plat_again == plat
            assert job_id_again == job_id

def test_golden_standalone_logic(fixture_data):
    _, golden = fixture_data
    standalone = golden["standalone"]
    
    # parse_email_response
    for case in standalone["parse_email_response"]:
        sub, body = parse_email_response(case["input"])
        assert [sub, body] == case["expected"]
        
    # clean_chatgpt_answer
    for case in standalone["clean_chatgpt_answer"]:
        assert clean_chatgpt_answer(case["input"]) == case["expected"]
        
    # match_option_to_answer
    for case in standalone["match_option_to_answer"]:
        assert match_option_to_answer(case["answer"], case["options"]) == case["expected"]
        
    # is_valid_email_draft
    for case in standalone["is_valid_email_draft"]:
        valid, err = is_valid_email_draft(case["subject"], case["body"])
        assert [valid, err] == case["expected"]


def test_reach_screening_parity_on_golden_posts(fixture_data):
    """Verify that reach.screening directly imported matches golden outputs."""
    from reach.screening.dismissed import (
        is_protected_tech_role as reach_is_protected,
        is_circumstantial_reason as reach_is_circumstantial,
    )
    from reach.screening.experience import extract_experience as reach_extract_exp
    from reach.screening.job_seeker import is_job_seeker_post as reach_is_job_seeker
    posts, golden = fixture_data
    golden_map = {g["id"]: g for g in golden["posts"]}

    for p in posts:
        pid = p["id"]
        expected = golden_map[pid]
        text = p.get("full_text") or ""
        headline = p.get("author_headline") or ""
        reason = p.get("rejection_reason") or ""

        assert reach_extract_exp(text) == expected["experience"]
        assert reach_is_job_seeker(text) == expected["is_job_seeker"]
        assert reach_is_protected(headline) == expected["is_protected_tech_role"]
        circumstantial = reach_is_circumstantial(reason) if reason else False
        assert circumstantial == expected["is_circumstantial_reason"]

