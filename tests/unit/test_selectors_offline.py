from pathlib import Path
import pytest
from playwright.sync_api import sync_playwright

FIXTURES_HTML_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "html"

@pytest.fixture(scope="module")
def browser_page():
    with sync_playwright() as p:
        browser = p.firefox.launch(headless=True)
        page = browser.new_page()
        yield page
        browser.close()

def test_linkedin_feed_card_selectors(browser_page):
    html = (FIXTURES_HTML_DIR / "linkedin_feed_card.html").read_text(encoding="utf-8")
    browser_page.set_content(html)
    
    card = browser_page.locator("div.feed-shared-update-v2").first
    assert card.count() == 1
    
    author_link = card.locator('a[href*="/in/"]').first
    assert author_link.count() == 1
    assert "Jane Recruiter" in author_link.inner_text()
    
    desc = card.locator("span.feed-shared-actor__description").first
    assert "Acme Corp" in desc.inner_text()
    
    post_body = card.locator("span.break-words").first
    assert "careers@acmecorp.com" in post_body.inner_text()

def test_linkedin_job_card_selectors(browser_page):
    html = (FIXTURES_HTML_DIR / "linkedin_job_card.html").read_text(encoding="utf-8")
    browser_page.set_content(html)
    
    card = browser_page.locator("div.job-card-container").first
    assert card.count() == 1
    
    title_link = card.locator("a.job-card-container__link").first
    assert "Senior Backend Engineer" in title_link.inner_text()
    assert "/jobs/view/4123456789/" in (title_link.get_attribute("href") or "")
    
    company = card.locator("span.job-card-container__primary-description").first
    assert "CloudTech Solutions" in company.inner_text()
    
    easy_apply_btn = card.locator("button.jobs-apply-button").first
    assert easy_apply_btn.count() == 1
    assert "Easy Apply" in easy_apply_btn.inner_text()

def test_linkedin_easy_apply_modal_selectors(browser_page):
    # Step 1
    html1 = (FIXTURES_HTML_DIR / "linkedin_easy_apply_step1.html").read_text(encoding="utf-8")
    browser_page.set_content(html1)
    
    modal = browser_page.locator("div.jobs-easy-apply-modal").first
    assert modal.count() == 1
    
    phone_input = modal.locator("input[type='tel']").first
    assert phone_input.input_value() == "9876543210"
    
    next_btn = modal.locator("button[aria-label='Continue to next step']").first
    assert next_btn.count() == 1
    
    # Step 2
    html2 = (FIXTURES_HTML_DIR / "linkedin_easy_apply_step2.html").read_text(encoding="utf-8")
    browser_page.set_content(html2)
    
    q_input = browser_page.locator("input#q1").first
    assert q_input.count() == 1
    
    radio_opts = browser_page.locator("input[type='radio']")
    assert radio_opts.count() == 2
    
    select_opt = browser_page.locator("select#q3").first
    assert select_opt.count() == 1
    
    submit_btn = browser_page.locator("button[aria-label='Submit application']").first
    assert submit_btn.count() == 1

def test_indeed_smart_apply_selectors(browser_page):
    html = (FIXTURES_HTML_DIR / "indeed_smart_apply.html").read_text(encoding="utf-8")
    browser_page.set_content(html)
    
    comp = browser_page.locator("div.jobsearch-JobComponent").first
    assert comp.count() == 1
    assert comp.get_attribute("data-jk") == "af76c98d0fc61487"
    
    title = browser_page.locator("h1.jobsearch-JobInfoHeader-title").first
    assert "Full Stack Python Developer" in title.inner_text()
    
    apply_btn = browser_page.locator("button#indeedApplyButton, [data-testid='indeedApply']").first
    assert apply_btn.count() == 1

def test_chatgpt_selectors(browser_page):
    html = (FIXTURES_HTML_DIR / "chatgpt_reply.html").read_text(encoding="utf-8")
    browser_page.set_content(html)
    
    assistant_msg = browser_page.locator("div[data-message-author-role='assistant']").first
    assert assistant_msg.count() == 1
    assert "Subject: Application for Senior Python Developer" in assistant_msg.inner_text()
    
    textarea = browser_page.locator("div#prompt-textarea").first
    assert textarea.count() == 1
    
    send_btn = browser_page.locator("button[data-testid='send-button']").first
    assert send_btn.count() == 1

def test_gmail_compose_selectors(browser_page):
    html = (FIXTURES_HTML_DIR / "gmail_compose.html").read_text(encoding="utf-8")
    browser_page.set_content(html)
    
    dialog = browser_page.locator("div[role='dialog']").first
    assert dialog.count() == 1
    
    subj = dialog.locator("input[name='subjectbox']").first
    assert subj.count() == 1
    assert subj.input_value() == "Application for Senior Python Engineer"
    
    body = dialog.locator("div[aria-label='Message Body']").first
    assert body.count() == 1
    assert "Please find my resume attached" in body.inner_text()
    
    send_btn = dialog.locator("div[role='button'].T-I-atl").first
    assert send_btn.count() == 1
