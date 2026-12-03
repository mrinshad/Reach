# Retired Legacy Scripts Ledger (Step 5.4)

Every script formerly in `scripts/` has been replaced by `reach/cli.py` (invocable via `python3 cli.py <cmd>` or `python3 -m reach <cmd>`), migrated into automated tests under `tests/`, or retired as superseded one-off tooling (recoverable from git history / tag `stage-4-done`).

| Retired File (`scripts/`) | Category | Replacement / Reason Retired |
|---|---|---|
| `infopark_jobs_search.py` | Crawler CLI | `reach crawl infopark` (canonical code in `reach/sources/infopark.py`) |
| `linkedin_posts_search.py` | Crawler CLI | `reach crawl linkedin_posts` (canonical code in `reach/sources/linkedin_posts.py`) |
| `linkedin_job_search.py` | Crawler CLI | `reach crawl linkedin_jobs` (canonical code in `reach/sources/linkedin_jobs.py`) |
| `indeed_job_search.py` | Crawler CLI | `reach crawl indeed` (canonical code in `reach/sources/indeed.py`) |
| `batch_answer_questions_via_chatgpt.py` | Question Bank CLI | `reach answer-questions` & `POST /api/v2/apply/questions/answer` (`reach/apply/question_bank.py`) |
| `feed_approved_questions_to_chatgpt.py` | Question Bank CLI | `reach answer-questions --feed-first` (`reach/apply/question_bank.py:feed_approved_questions`) |
| `sync_feed_and_answer_pending.py` | Question Bank CLI | `reach answer-questions --feed-first` (combined workflow in `reach/apply/question_bank.py`) |
| `backfill_screening_questions.py` | Maintenance | `reach maintenance backfill-questions` (`reach/cli.py`) |
| `filter_dismissed_roles.py` | Maintenance | Automatic `reach/screening/dismissed.py` + `reach maintenance sync-dismissed` |
| `cleanup_screening_questions.py` | One-off DB cleanup | Historical one-off migration script already applied; Question Bank consolidated in `reach/apply/question_bank_store.py` |
| `enrich_screening_questions.py` | One-off DB seed | Historical one-off seed already persisted in `screening_questions` |
| `process_posts_with_chatgpt.py` | Outreach script | `reach pipeline` & `POST /api/v2/outreach/generate` (`reach/outreach/runners.py`) |
| `prepare_gmail_draft.py` | Outreach script | `POST /api/v2/outreach/{job_id}/open-gmail` (`reach/outreach/gmail.py`) |
| `run_continuous_pipeline.py` | Pipeline CLI | `reach pipeline` (`reach/cli.py`) |
| `test_firefox_chatgpt.py` | Auth / Smoke probe | `reach login chatgpt` (`reach/track/health.py`) & `tests/unit/test_selectors_offline.py` |
| `test_chatgpt_conversation.py` | Manual ChatGPT test | `tests/unit/test_outreach.py` |
| `test_cdp_connection.py` | Dead Chrome CDP test | Chrome CDP retired (Firefox persistent profile standard per ADR 0003) |
| `demo_pipeline_single_post.py` | One-off demo | Retired manual prototype |
| `inspect_indeed_questionnaires.py` (+ `indeed_questionnaires_inspected.json`) | Diagnostic probe | Superseded by `reach/apply/indeed_apply.py` + `tests/unit/test_selectors_offline.py` |
| `test_indeed_apply_10.py` | Manual batch test | `reach apply --platform indeed` + `tests/integration/test_api_v2_contracts.py` |
| `test_indeed_manual_10_apply.py` (+ `test_indeed_manual_10_results.json`) | Manual batch test | `reach apply --platform indeed` + archived results |
| `verify_headed_logins.py` | Stage 0 helper | Replaced by `reach login <service>` (`reach/cli.py`) |
| `test_dry_run_send.py` | Stage 0 helper | Covered permanently by `tests/unit/test_outreach.py` & `tests/unit/test_apply.py` |
| `capture_baseline_screenshots.py` | Stage 0 helper | Baseline screenshots already captured in `docs/redesign/baseline/`; UI snapshot checks belong in Stage 6 |
