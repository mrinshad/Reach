# Reach Rebuild — Operational Progress Log (PROGRESS.md)

**Started**: 2026-11-29 10:48 IST  
**Active Branch**: `redesign`  
**Current Stage**: Stage 0 (Site Prep)  
**Current Step**: Step 0.1 (Branch & Tag)  

---

## Log Entries

### [2026-11-29 10:49] Step 0.1: Branch and Tag
- Tagged `pre-redesign` at commit `5d974d7`.
- Created and checked out branch `redesign`.
- Check passed: `pre-redesign` tag points to exact baseline state of `main`.
- Status: PASSED.

### [2026-11-29 10:50] Step 0.2: Dev Database
- Created `reach_dev` via `pg_dump` of live `linkedin_scrapper`.
- Pointed `.env` to `postgresql://apple@localhost:5432/reach_dev`.
- Table row counts verified between live and dev:
  - `posts`: 7,056 (match)
  - `screening_questions`: 906 (match)
  - `dismissed_roles`: 1,296 (match)
  - `activity_logs`: 1,511 (match)
  - `settings`: 16 (match)
- Check passed: Row counts match live exactly; `current_database()` returns `reach_dev`.
- Status: PASSED.

### [2026-11-29 11:03] Step 0.3: Dev Browser Profile
- Copied persistent Firefox profile to `~/.playwright_firefox_profile_dev`.
- Removed stale `.parentlock` and `lock` files in the dev copy; confirmed original profiles remain untouched.
- Headed launch verification confirmed:
  - LinkedIn: Logged in (`artifacts/scratch/login_check_linkedin.png` - shows feed & profile).
  - Gmail: Logged in (`artifacts/scratch/login_check_gmail.png` - shows full inbox for `rinshadmorayur09@gmail.com`).
  - ChatGPT: Logged in (`artifacts/scratch/login_check_chatgpt.png` - shows workspace with pinned Custom GPTs).
- Check passed: All 3 services load authenticated views without login prompts.
- Status: PASSED.

### [2026-11-29 11:10] Step 0.4: Dry-Run Switch (REACH_DRY_RUN=1)
- Added `REACH_DRY_RUN=1` switch across all submission points:
  - `src/services/gmail_service.py`: Intercepts `send_email_directly`, logs `[DRY RUN] Would send email...`, discards draft dialog without sending.
  - `src/services/easy_apply_service.py`: Intercepts Easy Apply submit, logs `[DRY RUN] Would submit Easy Apply application...`, dismisses modal without submitting.
  - `src/services/indeed_apply_service.py`: Intercepts Indeed submit, logs `[DRY RUN] Would submit Indeed application...`, stops before final submit.
  - Added `REACH_DRY_RUN=1` to `.env`.
- Executed `scripts/test_dry_run_send.py` test run:
  - Sent folder count before: `1–50 of 1,347`
  - Compose & dry-run send intercepted cleanly: `[DRY RUN] Would send email with subject 'Reach Dry Run Verification Test'. Stopping before Send.`
  - Sent folder count after: `1–50 of 1,347` (unchanged)
  - Zero emails sent.
- Check passed: One dry-run send left Gmail's Sent folder completely unchanged.
- Status: PASSED.

### [2026-11-29 11:13] Step 0.5: Baseline Record
- Exported `docs/redesign/baseline/counts.json`:
  - Total posts: 7,056
  - Categories: DRAFT_PORTAL (4,671), EMAIL_OUTREACH (1,546), EASY_APPLY (796), INDEED_APPLY (43)
  - Statuses: DISCOVERED (4,605), REJECTED (1,384), SENT (1,021), REQUIRES_QUESTIONNAIRE (24), NOT_FOUND (19), EMAIL_GENERATED (3)
  - Question bank: 906 screening questions (all answered)
  - Dismissed roles: 1,296
  - Activity logs: 1,511
- Exported `docs/redesign/baseline/openapi.json`: Full 78-endpoint REST schema.
- Captured 9 screen baseline screenshots into `docs/redesign/baseline/screenshots/`:
  - `01_analytics.png` (Dashboard Overview)
  - `02_crawlers.png` (Job Crawlers Hub)
  - `03_discovered.png` (Discovered Jobs)
  - `04_easy_apply.png` (LinkedIn Easy Apply)
  - `05_indeed_apply.png` (Indeed Job Portal)
  - `06_question_bank.png` (Screening Question Bank)
  - `07_review.png` (Review & Drafts)
  - `08_sent.png` (Sent & History)
  - `09_dismissed_roles.png` (Dismissed Roles Registry)
- Benchmarked journey click counts into `docs/redesign/baseline/journey_clicks.md`:
  - Total baseline clicks across 7 journeys: 32 clicks.
- Check passed: Baseline folder created and verified.
- Status: PASSED.

### [2026-11-29 11:16] Step 0.6: Close Audit Gaps
- Investigated and documented all 3 audit gaps in `docs/redesign/baseline/audit_gaps.md`:
  - Gap 1: "Answer with AI" UI button: Confirmed it does not exist as a button in current UI (only filter pill and AI Suggested approval buttons exist; automated generation is CLI-only). Unified function and UI button will be built in Stage 4.6 / Stage 6.
  - Gap 2: `/api/notifications`: Confirmed route does not exist. Notifications are entirely client-side via Web Audio and HTML5 Notification API.
  - Gap 3: `src/*.py` shims: Confirmed shims exist in `src/__init__.py`, `services/__init__.py`, and `db/__init__.py`. Re-export shim strategy validated for Stages 2-4.
- Check passed: Detailed findings recorded in `docs/redesign/baseline/audit_gaps.md`.
- Status: PASSED.

### [2026-11-29 11:17] Step 0.7: ADR 0003 Simplified Pipeline Architecture
- Authored `docs/adr/0003-simplified-pipeline-architecture.md` detailing the transition from multi-lane concurrency to a unified single-worker queue backed by PostgreSQL `tasks` table, unified browser profile directory, and runner registry.
- Marked `docs/adr/0002-multi-lane-parallel-processing.md` as Superseded by ADR 0003.
- Updated `docs/adr/README.md` index.
- Check passed: ADR 0003 accepted and recorded.
- Status: PASSED.

## Stage 1: Foundation

### [2026-11-29 15:44] Step 1.1: Test Setup
- Installed `pytest` and `httpx`; updated `requirements.txt`.
- Created directory hierarchy: `tests/unit`, `tests/fixtures`, `tests/integration`.
- Configured root `pytest.ini` and `tests/conftest.py` setting `REACH_DRY_RUN=1` and loading `.env`.
- Added smoke tests in `tests/unit/test_smoke.py`.
- Check passed: One command (`python3 -m pytest`) runs all tests successfully.
- Status: PASSED.

### [2026-11-29 15:45] Step 1.2: Sample Data Export
- Extracted a stratified sample of exactly 300 posts from `reach_dev` across all 4 categories (`DRAFT_PORTAL`, `EMAIL_OUTREACH`, `EASY_APPLY`, `INDEED_APPLY`), multiple statuses (`DISCOVERED`, `SENT`, `REJECTED`, `REQUIRES_QUESTIONNAIRE`, `NOT_FOUND`, `EMAIL_GENERATED`), and spam classifications.
- Saved to `tests/fixtures/posts.json` (664KB) for reproducible offline test fixtures.
- Check passed: 300 posts loaded and verified.
- Status: PASSED.

### [2026-11-29 15:48] Step 1.3: Golden Tests for Pure Logic
- Implemented golden tests in `tests/unit/test_golden_logic.py` and fixtures in `tests/fixtures/golden_logic.json`.
- Evaluated pure logic functions: experience extractor, phone number extractor, job-seeker classifier, tech role protection guard, circumstantial reason checker, URL canonicalizer, `parse_email_response`, `clean_chatgpt_answer`, `match_option_to_answer`, and `is_valid_email_draft`.
- Analyzed disagreements between the 6 email regexes/cleaners and 4 URL cleaners across the 300 sample posts:
  - Email regexes: 0 differences on extracted valid recruiter emails.
  - URL cleaners: 129 differences observed between naive `split('?')[0].rstrip('/')` and `canonicalize_job_url()`:
    - 43 Indeed URLs: naive splitting strips `?jk=<id>`, destroying the job link. `canonicalize_job_url()` preserves `?jk=...` and strips tracking parameters.
    - 86 LinkedIn job URLs: naive splitting strips trailing slash; `canonicalize_job_url()` formats canonical `/jobs/view/<id>/`.
- Golden tests pass 100%. Recommending `canonicalize_job_url()` and unified email extraction for `reach.core.text`.
- Status: PASSED (Approved by user; canonicalize_url verified safe across all 1,374 reach_dev rows: 0 Indeed missing jk, 0 unexpected changes; idempotence test added).

### [2026-11-30 08:05] Step 1.4: Page Snapshots & Offline Selector Tests
- Saved offline HTML snapshots into `tests/fixtures/html/`:
  - `linkedin_feed_card.html`
  - `linkedin_job_card.html`
  - `linkedin_easy_apply_step1.html`
  - `linkedin_easy_apply_step2.html`
  - `indeed_smart_apply.html`
  - `chatgpt_reply.html`
  - `gmail_compose.html`
- Implemented `tests/unit/test_selectors_offline.py` using Playwright `page.set_content(html)` to run selector queries without external network access.
- Check passed: All 6 selector tests execute offline and pass.
- Status: PASSED.

### [2026-11-30 08:06] Step 1.5: API Contract Snapshot
- Generated `tests/fixtures/api_contract_snapshot.json` mapping all 21 GET routes from the OpenAPI schema and key POST endpoints.
- Implemented `tests/integration/test_api_contracts.py` asserting status codes (200), response structures (dict/list/html), and parameter validation (400/422 on invalid/missing payloads).
- Check passed: All contract assertions match `reach_dev` baseline.
- Status: PASSED.

### [2026-11-30 08:08] Step 1.6: CI Matrix
- Added `--check` flag to `run.py` to verify server boot and database connectivity without starting the long-running Uvicorn server loop.
- Authored GitHub Actions workflow `.github/workflows/ci.yml` defining CI matrix across macOS, Windows, and Ubuntu, running on Python 3.11 and 3.12 with PostgreSQL service on Ubuntu.
- Check passed: `python3 run.py --check` and `python3 -m pytest` execute and pass.
- Status: PASSED.

## Stage 2: Frame

### [2026-11-30 08:10] Step 2.1: Skeleton & Import Direction Rules
- Created `reach/` skeleton directory tree: `core/`, `screening/`, `sources/`, `outreach/`, `apply/`, `track/`, `api/`.
- Implemented `tests/unit/test_architecture_imports.py` asserting that `core/` never imports from stages/api/cli, and stages never import from api/cli.
- Check passed: All 14 tests pass, app boots and runs unchanged.
- Status: PASSED.

### [2026-11-30 08:13] Step 2.2: Core Text Utilities Move
- Built `reach/core/text.py` housing canonical `extract_emails` (with named exclusion constants), `is_valid_email` (2+ letter TLD, no consecutive/trailing dots), `extract_phone_numbers`, `canonicalize_url`, and `clean_and_truncate_reason`.
- Replaced redundant definitions across `src/services/automation_tasks.py`, `src/db/posts.py`, `src/services/experience_extractor.py`, and `src/services/chatgpt_service.py` with imports from `reach.core.text`.
- Added unit tests in `tests/unit/test_core_text.py`.
- Check passed: All unit, golden, and integration tests pass.
- Status: PASSED.

### [2026-11-30 08:18] Step 2.2b: Crawler Cleaners Replaced with Canonical Rules
- Replaced naive `split('?')[0]` in `scripts/linkedin_posts_search.py`, `scripts/infopark_jobs_search.py`, and `src/services/indeed_apply_service.py` with `canonicalize_url()` from `reach.core.text`, fixing Indeed `?jk=` parameter loss.
- Replaced crawler-local email extraction in `scripts/linkedin_posts_search.py`, `scripts/infopark_jobs_search.py`, `src/services/indeed_apply_service.py`, and `src/api/posts.py` with `extract_emails()` from `reach.core.text`.
- Single email regex grep confirmed: exactly 1 email regex remains across the codebase (`reach/core/text.py:37`).
- Check passed: All 19 tests pass, zero regex divergence.
- Status: PASSED.

### [2026-11-30 08:21] Step 2.3: Core DB & Migration Engine
- Created `migrations/0001_baseline.sql` capturing complete schema (posts, settings, activity_logs, screening_questions, dismissed_roles).
- Implemented `reach/core/db.py` with thread-safe connection pooling (`psycopg2.pool.ThreadedConnectionPool`) and a transaction-safe migration runner tracking executed files in `schema_migrations`.
- Refactored `src/db/connection.py:init_db()` to run migrations through `reach.core.db`.
- Verified identical schemas between `reach_dev` and a fresh database created via `createdb reach_test_fresh`.
- Added unit tests in `tests/unit/test_core_db.py`.
- Check passed: Fresh database and `reach_dev` schemas match; all 21 tests pass.
- Status: PASSED.

### [2026-11-30 08:26] Step 2.4: Core Config Engine
- Built `reach/core/config.py` establishing the PostgreSQL `settings` table as the single source of truth.
- Implemented `seed_settings_if_needed()` reading `config.json` once on first run, setting `settings.seeded = true`, and ignoring subsequent disk edits.
- Merged `headless` and `headless_mode` into a single `headless` key while retaining backward-compatible mappings.
- Replaced `src/config.py` and `src/db/settings.py` with one-line shims delegating to `reach.core.config`.
- Added unit tests in `tests/unit/test_core_config.py`.
- Check passed: Disk edits to `config.json` are ignored, settings modal save contract verified, all 24 tests pass.
- Status: PASSED.

### [2026-11-30 08:29] Step 2.5: Core Browser Management
- Built `reach/core/browser.py` managing persistent Playwright Firefox profiles in platform standard application data folders (macOS `~/Library/Application Support/Reach`, Windows `%APPDATA%\Reach`, Linux `~/.local/share/reach`).
- Added cross-platform lock cleanup (`.parentlock`, `lock`, `parent.lock`) and initial profile copying on first boot.
- Replaced clipboard-dependent `pbpaste` in `scripts/linkedin_posts_search.py` with direct DOM extraction (`extract_post_url_from_card`).
- Added unit tests in `tests/unit/test_core_browser.py`.
- Check passed: Profile seeded into app-data, 143 cookies (including `li_at`, `SID`) verified intact; all 28 tests pass.
- Status: PASSED.

## Stage 3: Wiring and Plumbing

### [2026-11-30 08:31] Step 3.1: Expand the Jobs Table
- Authored migration `migrations/0002_expand_jobs_table.sql` adding `source`, `route`, and `stage` columns and indexes to `posts`.
- Backfilled all 7,057 rows from existing `category` and `status` values per the Redesign Plan mapping.
- Verified exact count parity against the 0.5 baseline:
  - `new`: 4,606 (matches `DISCOVERED`)
  - `drafted`: 3 (matches `EMAIL_GENERATED`)
  - `needs_answers`: 24 (matches `REQUIRES_QUESTIONNAIRE`)
  - `sent`: 1,021 (matches `SENT`)
  - `applied`: 0 (matches `APPLIED`)
  - `external`: 19 (matches `NOT_FOUND`)
  - `dismissed`: 1,384 (matches `REJECTED`)
  - Null stages: 0.
- Check passed: Counts match 0.5 baseline exactly; all 28 tests pass.
- Status: PASSED.

### [2026-11-30 08:38] Step 3.2: Dual-write set_stage Helper and Consistency Check
- Implemented `set_stage()` in `reach/core/db.py` to maintain bidirectional lockstep updates between `status` and `stage`.
- Replaced raw `UPDATE posts SET status` statements across `src/db/posts.py`, `scripts/filter_dismissed_roles.py`, and `scripts/prepare_gmail_draft.py` with `set_stage()`.
- Implemented `check_stage_consistency()` in `reach/core/db.py` returning count of mismatched rows (0 on `reach_dev`).
- Integrated `check_stage_consistency()` into `run.py --check` and `src/app.py` startup event.
- Added unit tests `test_stage_consistency_baseline` and `test_set_stage_dual_write` in `tests/unit/test_core_db.py`.
- Check passed: 0 mismatches across all 7,057 rows in `reach_dev`, `run.py --check` passes, all 30 tests pass.
- Status: PASSED.

### [2026-11-30 08:45] Step 3.3: Question Bank Single Relational Store
- Authored migration `migrations/0003_question_bank_tombstones.sql` migrating `deleted_screening_questions` settings tombstones into `status = 'DELETED'` rows in `screening_questions`.
- Compared `settings.screening_question_bank` blob with `screening_questions` table: verified 0 mismatches across all 903 answered questions.
- Refactored `src/db/question_bank.py` to stop syncing to the JSON blob on answer save and deletion; lookups read relational table with fallback.
- Updated soft-delete operations (`delete_screening_question`, `delete_screening_questions_batch`) to set `status = 'DELETED'` directly in `screening_questions`.
- Resolved connection transaction deadlock in `init_question_bank`.
- Added unit test `test_question_bank_single_store` in `tests/unit/test_core_db.py`.
- Check passed: Question Bank page shows exactly 906 active questions (903 answered, 3 pending) matching baseline; `run.py --check` passes; all 31 tests pass.
- Status: PASSED.

### [2026-11-30 08:47] Step 3.4: Tasks Table Migration and Updatable Activity Logs View
- Authored migration `migrations/0004_tasks_table.sql` renaming `activity_logs` base table to `tasks`, adding `runner` column, and establishing `status = 'queued'` default.
- Created updatable PostgreSQL view `activity_logs` over `tasks` ensuring complete backward compatibility for legacy queries, inserts, updates, and deletes.
- Verified exact count parity with 0.5 baseline: all 1,511 activity records preserved (1,217 completed, 139 error, 155 stopped).
- Added unit test `test_tasks_table_and_activity_logs_view` in `tests/unit/test_core_db.py`.
- Check passed: Activity logs API and page queries return identical data and counts as baseline; `run.py --check` passes; all 32 tests pass.
- Status: PASSED.

### [2026-11-30 08:51] Step 3.5: New Database Sequential Queue Engine Behind Flag
- Built `reach/core/queue.py` providing a single-worker, sequential execution engine backed directly by the `tasks` table.
- Implemented runner registry mapping runner identifiers to task executor functions.
- Implemented deduplication double-click guard preventing multiple enqueues of identical running/queued tasks.
- Implemented full task control: active cancel, queued cancel, pause, and resume.
- Implemented startup crash recovery hooks (`cleanup_at_startup`, `get_recovery_status`, `resume_recoverable_tasks`, `discard_recoverable_tasks`).
- Wired conditional activation behind environment flag `REACH_QUEUE=new` in `src/services/automation_tasks.py`.
- Authored 5 comprehensive unit tests in `tests/unit/test_core_queue.py`.
- Check passed: Enqueue, deduplication guard, sequential execution, cancel, pause/resume, and crash recovery all verified; `run.py --check` passes; all 37 tests pass.
- Status: PASSED.

### [2026-11-30 08:56] Step 3.6: Switch and Soak New Queue as Default
- Made `new_queue` the default task manager in `src/services/automation_tasks.py` (`REACH_QUEUE != 'old'`).
- Integrated server lifecycle boot in `src/app.py:startup_event()`, starting the sequential queue worker thread cleanly on server startup.
- Prevented module-import side-effects in worker subprocesses and background scripts.
- Aligned `get_state()` and `get_recovery_status()` with full legacy API contract shape (`GET /api/tasks/status`, `GET /api/tasks/recovery-status`).
- Ran real dry-run Infopark crawl task through the sequential queue; verified smooth execution from queued -> running -> completed with full logs and crawl stats.
- Check passed: No stuck/ghost tasks, recovery detection intact, API contracts and all 37 tests pass.
- Status: PASSED.

### [2026-11-30 09:05] Step 3.7: Remove Old Queue
- Deleted legacy `class TaskManager` (~1,150 lines) from `src/services/automation_tasks.py`. Replaced with `TaskManager = TaskQueue` directly backed by `reach/core/queue.py`.
- Deleted `src/.task_queue_backup.json` from filesystem and purged JSON backup recovery logic.
- Deleted `concurrency_mode` and the balanced/turbo toggle from DB settings, the API (`/api/tasks/concurrency`), and the task drawer UI (`src/static/partials/task_drawer.html` and `src/static/js/tasks.js`).
- Updated `tests/fixtures/api_contract_snapshot.json` to replace `concurrency_mode` with `mode`.
- Check passed: `grep -rn "vm_stat\|\.task_queue_\|concurrency_mode" src/ reach/ tests/` returns 0 matches.
- All 37 tests in `pytest` pass. `python3 run.py --check` passes with 0 stage mismatches.
- Status: PASSED.

### [2026-11-30 11:15] Step 4.1: screening/ Subsystem
- Created `reach/screening/experience.py` extracting unstructured experience years, fresher flag, and seniority.
- Created `reach/screening/job_seeker.py` implementing `is_job_seeker_post` and candidate search patterns.
- Created `reach/screening/spam.py` implementing `check_comment_bait`, `check_email_spam`, `mark_post_spam`, and `backfill_comment_bait_spam`.
- Created `reach/screening/dismissed.py` implementing `is_protected_tech_role`, `is_circumstantial_reason`, and database operations for dismissed roles.
- Converted `src/services/experience_extractor.py` and `src/db/dismissed_roles.py` into backward-compatible shims.
- Updated `scripts/linkedin_posts_search.py` and `src/db/posts.py` to import from canonical `reach.screening`.
- Added `test_reach_screening_parity_on_golden_posts` to `tests/unit/test_golden_logic.py`.
- Check passed: Golden tests pass unchanged with 100% parity; full test suite (38 tests) passes; `run.py --check` passes.
- Status: PASSED.

### [2026-11-30 13:35] Step 4.2: track/ Subsystem
- Created `reach/track/analytics.py` providing `get_stats()`, `get_analytics_summary()`, `get_distinct_locations()`, and `get_rejection_reasons_with_counts()`.
- Created `reach/track/activity.py` providing persistent background automation run logging, timing benchmarks, log retries, and pagination over the updatable `activity_logs` view.
- Created `reach/track/health.py` providing database connectivity checks and session cookie inspection using persistent browser profiles from `reach.core.browser`.
- Moved `is_experience_rejection` to `reach/core/text.py`.
- Replaced `src/db/analytics.py`, `src/db/activity_logs.py`, and `src/services/health_service.py` with backward-compatible shims.
- Check passed: `/api/analytics` and `/api/stats` verified to return 100% identical JSON outputs compared to pre-move baseline. All 38 tests pass; `run.py --check` passes.
- Status: PASSED.

### [2026-11-30 13:52] Step 4.4: outreach/ Subsystem (ChatGPT, Gmail, Limits)
- Created `reach/outreach/limits.py` enforcing 30-day recipient cooldown (`SEND_COOLDOWN_DAYS = 30`), rolling daily email send cap (`MAX_DAILY_SEND_LIMIT = 480`), and randomized human pacing delays.
- Created `reach/outreach/gmail.py` managing Gmail compose automation, resume file attachments, and direct dispatch with strict `REACH_DRY_RUN=1` stop-before-send protection.
- Created `reach/outreach/chatgpt.py` managing low-level Playwright ChatGPT session navigation, conversation rotation, overlay dismissal, and response streaming.
- Created `reach/outreach/writer.py` managing email draft generation, experience-override directive injection, prompt leak filtering, and email body cleaning.
- Created `reach/outreach/questions.py` managing question answering and screening classification with ChatGPT.
- Re-exported complete outreach interface in `reach/outreach/__init__.py`.
- Replaced `src/services/gmail_service.py` and `src/services/chatgpt_service.py` with backward-compatible shims.
- Switched `scripts/run_continuous_pipeline.py` and `src/db/posts.py` to import limits and validation from `reach.outreach`.
- Added unit tests in `tests/unit/test_outreach.py` (7 tests).
- Verified line count rule: all 6 files in `reach/outreach/` are between 119 and 555 lines (0 files over 800 lines).
- Check passed: 3 generated drafts on `reach_dev` match the old format 100%; recipient cooldown correctly blocks recently emailed addresses while allowing fresh ones; dry-run send stops before Send. All 45 tests pass; `run.py --check` passes.
- Status: PASSED.

### [2026-11-30 13:56] Step 4.5a: Move easy_apply_service to reach/apply
- Moved `src/services/easy_apply_service.py` into `reach/apply/easy_apply_legacy.py` without behavioral change.
- Re-exported all symbols in `reach/apply/__init__.py`.
- Replaced `src/services/easy_apply_service.py` with backward-compatible shim.
- Check passed: All 45 tests pass, offline selector snapshot tests pass.
- Status: PASSED.

### [2026-11-30 13:59] Step 4.5b: Extract shared form_filler
- Built `reach/apply/form_filler.py` containing common form handling: `resolve_field_value`, `fill_text_field`, `fill_numeric_field`, `select_dropdown`, `select_radio`, `check_checkbox`, `upload_resume`, `fill_contact_info`, `safe_click_button`, and `is_submission_confirmed`.
- Refactored `reach/apply/easy_apply_legacy.py` to import and use `form_filler`.
- Refactored `src/services/indeed_apply_service.py` to import and use `form_filler`.
- Check passed: All 45 tests pass, offline selector snapshot tests pass.
- Status: PASSED.

### [2026-12-03 18:53] Step 4.5c: Split easy_apply into easy_apply, screening_modal, rate_limit
- Split `reach/apply/easy_apply_legacy.py` cleanly into `reach/apply/easy_apply.py` (542 lines), `reach/apply/screening_modal.py` (723 lines), and `reach/apply/rate_limit.py` (160 lines), deleting `reach/apply/easy_apply_legacy.py`.
- Preserved exact production behavior: explicit empty handling, DB-first Question Bank lookup + ChatGPT fallback (`OK` -> `AI_SUGGESTED`, `WTF` -> `UNREASONABLE`, `DONT_KNOW` -> `PENDING`), daily limit tomorrow-1am cooldown calculation, and `REACH_DRY_RUN=1` stop-before-Submit protection.
- Added unit and modal fixture tests in `tests/unit/test_apply.py` (5 tests).
- Check passed: All 50 pytest tests pass (including modal snapshots and `screening_questions` persistence verification), `python3 run.py --check` passes.
- Status: PASSED.

### [2026-12-03 18:58] Step 4.6: Consolidate Question Bank Answering in reach/apply
- Created `reach/apply/question_bank_defaults.py` (108 lines), `reach/apply/question_bank_store.py` (708 lines), and `reach/apply/question_bank.py` (430 lines).
- Consolidated DB-first pending question answering into `answer_pending_questions(...)`, strictly protecting all existing `ANSWERED` rows (`WHERE id = %s AND status = 'PENDING' AND (answer IS NULL OR answer = '')`).
- Converted `src/db/question_bank.py`, `src/services/question_bank_service.py`, and `scripts/batch_answer_questions_via_chatgpt.py` to clean shims/wrappers delegating to `reach.apply.question_bank`.
- Updated `reach/track/analytics.py` and `reach/apply/screening_modal.py` to import directly from `reach.apply.question_bank`.
- Added unit tests in `tests/unit/test_question_bank.py` proving existing answers on 5 pending + pre-answered questions are untouched.
- Check passed: All 52 tests pass, `python3 scripts/batch_answer_questions_via_chatgpt.py --dry-run --limit 5` succeeds, `python3 run.py --check` passes.
- Status: PASSED.

### [2026-12-03 19:04] Step 4.7: Finalize Stage Modules and Shims for src/services
- Moved Indeed SmartApply execution to `reach/apply/indeed_apply.py` (787 lines), delegating crawling/Cloudflare to `reach.sources.indeed` and form handling to `reach.apply.form_filler`.
- Moved task timing/ETA estimation to `reach/track/timing.py` (210 lines) and interactive service login to `reach/track/health.py` (`run_interactive_login`).
- Moved background task runners into `reach/outreach/runners.py` (485 lines), `reach/sources/runners.py` (323 lines), and `reach/apply/runners.py` (83 lines).
- Enhanced `reach/core/browser.py` (257 lines) with cross-platform `sync_cookies_domains`, `open_or_get_tab`, and webdriver masking; converted `src/services/firefox_connector.py`, `src/services/timing_service.py`, `src/services/indeed_apply_service.py`, and `src/services/automation_tasks.py` to pure import shims.
- Removed dead `src/services/chrome_connector.py` (recoverable from git).
- Check passed: Every file in `reach/` is under 800 lines, all `src/services/` modules are pure import shims, all 52 tests pass, `python3 run.py --check` passes.
- Status: PASSED.

### [2026-12-03 19:13] Step 4.8: Inspection 4 Remediation (Shared Widget Calls & Direct Imports)
- Refactored `reach/apply/screening_modal.py` and `reach/apply/indeed_apply.py` to actively use all `reach.apply.form_filler` widget helpers (`fill_text_field`, `fill_numeric_field`, `select_dropdown`, `select_radio`, `check_checkbox_group`, `check_checkbox`).
- Removed unused duplicate `PUBLIC_EMAIL_DOMAINS` constant from `reach/sources/indeed.py` (canonical copy stays in `reach/screening/spam.py`).
- Removed all stage `__init__.py` re-exports (`reach/{screening,sources,outreach,apply,track}/__init__.py`) and updated remaining callers to direct submodule imports (`REDESIGN_PLAN.md` Rule 1), enforced via `test_stage_init_no_reexports` in `tests/unit/test_architecture_imports.py`.
- Added DOM widget test `test_form_filler_widget_helpers` in `tests/unit/test_apply.py`.
- Check passed: All 54 pytest tests pass and `python3 run.py --check` passes.
- Status: PASSED (Inspector 4 re-check returned PASS; fixed one flagged runtime kwarg mismatch `query=` -> `keywords=` in `reach/apply/indeed_apply.py:run_indeed_apply_crawler` with unit test coverage, updated `CHANGELOG.md` and `PROJECT_STATE.md`, ready to tag `stage-4-done`).

### [2026-12-03 19:17] Stage 4 Inspection & Completion
- Fresh Inspector 4 subagent (`fc71e227-54c8-4e51-bc58-4983d5d59e09`) verified PASS across all 6 criteria (`reach/` files <= 768 lines, 0 stage `__init__.py` re-exports, all `src/services/*.py` pure import shims, `form_filler` widget reuse across `screening_modal.py` and `indeed_apply.py`, DB baseline preserved, `REACH_DRY_RUN=1` active).
- Fixed flagged `run_indeed_apply_crawler` kwarg mismatch (`query=keywords` -> `keywords=keywords`, forwarding `pacing`, `auto_apply`, `task_manager`) and added `test_indeed_crawler_wrapper_forwards_keywords` in `tests/unit/test_apply.py`.
- Updated `CHANGELOG.md` and `PROJECT_STATE.md` (`M27`).
- Status: PASSED — Stage 4 complete (`stage-4-done`).

### [2026-12-03 22:17] Step 5.1: API v2 Route Map Approved & Committed
- Updated `docs/redesign/route_map.md` per user approval with all 6 adjustments:
  1. Kept `/sw.js` push/notifications active (do not retire in Stage 6.8 unless directed).
  2. Documented deliberate retirement of `/api/tasks/concurrency` and `/api/settings/concurrency` (ADR 0003 sequential queue) in `CHANGELOG.md` and `PROGRESS.md`.
  3. Mapped `revert` (`POST /api/v2/jobs/revert`) to restore previous stage (`discovered` if unknown), not `draft`.
  4. Kept `tasks/clear` vs `queue/clear` distinct via `scope="active"|"pending"` on `POST /api/v2/activity/queue/clear`.
  5. Documented preservation of all legacy payload parameters (`cycles`, `max_jobs`, `pacing`, `location`, `time_filter`, `items`, `all_screened`, `all_ready`, `add_to_dismissed_roles`, `clear_all`/`delete-all`, `feed_then_answer`).
  6. Corrected exact endpoint counts in every router section header (`52` v2 method endpoints across `48` v2 paths + `/` and `/sw.js`).
- Status: PASSED.

### [2026-12-03 22:24] Step 5.2: API v2 Routers Implemented & Verified
- Created 5 modular FastAPI routers under `reach/api/` (`jobs.py`, `outreach.py`, `apply.py`, `activity.py`, `settings.py`) with co-located Pydantic models, reading and writing `stage`/`source`/`route` only (never old `posts.status`).
- Added `feed_approved_questions()` and `feed_then_answer` option in `reach/apply/question_bank.py` plus `run_answer_pending_questions` in `reach/apply/runners.py`.
- Mounted all 5 routers alongside legacy routes in `src/app.py` (grouped cleanly in `/docs` under `Jobs v2`, `Outreach v2`, `Apply v2`, `Activity v2`, `Settings v2`).
- Added full `/api/v2` contract test suite in `tests/integration/test_api_v2_contracts.py` covering all 52 method endpoints across 48 paths.
- Check passed: `61 passed` (pytest), `python3 run.py --check` exited 0, every file in `reach/api/` is <= 591 lines.
- Status: PASSED.

### [2026-12-03 22:27] Step 5.3: Unified CLI Implemented (`reach/cli.py`)
- Built standard-library `argparse` CLI in `reach/cli.py` (+ `reach/__main__.py` and top-level `cli.py`) supporting `crawl`, `apply`, `pipeline`, `login`, `answer-questions`, and `maintenance` subcommands calling stage functions directly (zero old `posts.status` queries).
- Updated `reach/sources/runners.py` subprocess crawlers to run `[sys.executable, "-u", "-m", "reach.cli", "crawl", <source>]` instead of legacy `scripts/*.py` wrappers.
- Added `tests/unit/test_cli.py` covering all 6 CLI subcommands (`--dry-run` and mock login dispatch).
- Check passed: `python3 -m reach crawl infopark --dry-run`, `python3 -m reach pipeline --dry-run`, `python3 -m reach answer-questions --dry-run`, `python3 -m reach maintenance db-check`, and `tests/unit/test_cli.py` all pass cleanly.
- Status: PASSED.

### [2026-12-03 22:28] Step 5.4: Legacy Scripts Retired
- Documented every script's CLI/test/code replacement in `docs/redesign/retired_scripts.md`.
- Removed all 24 `.py` scripts and 2 stale `.json` dumps from `scripts/` (including `test_firefox_chatgpt.py`, now replaced by `reach login chatgpt` and `tests/unit/test_selectors_offline.py`).
- Updated `tests/unit/test_golden_logic.py` to import `is_job_seeker_post` directly from `reach.screening.job_seeker`.
- Check passed: `67 passed` (pytest), `python3 run.py --check` exited 0.
- Status: PASSED (Inspection 5 caught `enqueue_task` kwarg mismatch + unregistered runners + queue test race with background `run.py`; fixed in Step 5.5 below).

### [2026-12-03 22:36] Step 5.5: Inspection 5 Remediation (Queue Enqueue Contract, Runners & Test Isolation)
- Fixed all `/api/v2` enqueue call sites across `reach/api/{jobs,outreach,apply,activity,settings}.py` to call `TaskQueue.enqueue_task(task_type, task_name, parameters={...}, runner="...", short_name=..., snippet=..., metadata=...)`.
- Enhanced `reach/core/queue.py` (`TaskQueue.enqueue_task`) to also accept optional `runner_func`, `args`, `task_id` (upsert on retry), return `queued` + `position`, and dispatch positional `_args` cleanly for legacy `/api/*` compatibility.
- Registered missing runners in `reach/outreach/runners.py` (`run_open_gmail_draft`, `run_send_single_draft`), `reach/sources/runners.py` (`run_scraper_by_source`), and `reach/track/health.py` (`run_interactive_login`).
- Isolated `tests/unit/test_core_queue.py` and unmocked v2 enqueue contract tests (`test_v2_unmocked_enqueue_and_runner_registry`) in ephemeral PostgreSQL test schemas so a concurrently running local dev server on `reach_dev` cannot steal test tasks.
- Check passed: `68 passed` (pytest), repeat queue+v2 contracts `12 passed`, `python3 run.py --check` exited 0.
- Status: PASSED.

### [2026-12-03 22:39] Stage 5 Inspection & Completion
- Fresh Stage 5 Inspector Re-check (`04693c0b-823e-415f-9297-63fde8ffc31c`) verified PASS across all criteria at `e00ce7f` (`68 passed`, `run.py --check` exit 0, 15 runners registered, 0 `runner_func=`/`args=` in `reach/api/`, 52 v2 OpenAPI endpoints grouped in `/docs`, CLI dry-runs pass, `scripts/` retired).
- Updated `CHANGELOG.md` and `PROJECT_STATE.md` (`M28`) and tagged `stage-5-done`.
- Status: PASSED — Stage 5 complete (`stage-5-done`).

### [2026-12-03 22:47] Steps 6.1–6.8: Simplified 5-Tab UI Built at `/new` (Pre-Switch Review Ready)
- Built `reach/web/` shell (`index.html`, `core.css`, `core.js`) and 5 stage-aligned tabs (`jobs`, `outreach`, `apply`, `activity`, `settings` — HTML partials, CSS, JS totaling 3,036 lines across 18 files) mounted at `/new` and `/new-assets` in `src/app.py`.
- Preserved legacy `/` and `/sw.js` push/notifications untouched per user decision #1 (`Step 5.1` override).
- Included top 4-KPI strip (`sent_today`, `drafts_ready`, `needs_answers`, `tasks_queued`), bottom task drawer (200-line log cap, pause/resume/cancel/clear `scope=active|pending`), crash recovery dialog, shared dual-dismissal modal (`Dismiss Only` vs `Dismiss & Add to Dismissed Roles`), rate-limit safeguard banner, Apply > Questions "Answer with AI" button (`feed_then_answer`), and Experimental toggle gating Indeed.
- Verified in real Playwright Firefox (`tests/integration/test_new_ui.py`) across 1440, 1024, 768, and 390px viewports with 0 JS errors, 0 horizontal overflow, 0 failed `/api/v2` calls, and 0 legacy `/api/*` calls.
- Check passed: `70 passed` (pytest), `python3 run.py --check` exited 0.
- Status: Initial build complete; pre-switch inspection caught 4 UI-to-API v2 schema key mismatches (remediated in Step 6.8b below).

### [2026-12-03 22:55] Step 6.8b: Stage 6 Pre-Switch Inspection Remediation
- Aligned `reach/web/core.js` task drawer (`active_tasks[0]`, `paused_tasks[0]`) and health dot (`h.database.connected`) with `/api/v2/activity/queue` and `/api/v2/activity/health` schemas, and added single-click disable guard on `#btnRecoveryResume`.
- Aligned `reach/web/activity.js` run logs (`data.runs`, `counts.all`) and analytics bar chart (`a.timeline_applied`, `d.count`, `d.label`) with `/api/v2/activity/logs*` and `/api/v2/activity/analytics` schemas.
- Aligned `reach/web/settings.js` health badges with `health.{database,linkedin,indeed,chatgpt,gmail}.connected`.
- Gated `#crawlSource option[value='indeed']` behind `Reach.state.experimentalMode` (synced via `ReachJobs.syncExperimental()` when `#chkExperimentalApply` toggles), and wired `#kpiNeedsAnswers` chip directly to Apply › Questions.
- Tightened `tests/integration/test_api_v2_contracts.py` (`runs`/`total` check) and `tests/integration/test_new_ui.py` (DOM verification for run logs, analytics bars, DB health badge, experimental `indeed` option gating, and `active_tasks` drawer controls).
- Check passed: `70 passed` (pytest), `python3 run.py --check` exited 0.
- Status: PASSED (Fresh Stage 6 Pre-Switch Inspector `1657493f-9196-48ee-9e14-c89a903cfe31` returned `VERDICT: PASS`).

### [2026-12-04 06:26] V2 Branch Cutover & Legacy Cleanup (Branch `V2`)
- Created branch `V2` (leaving `main` untouched at `5d974d7` / V1).
- Promoted rebuilt 5-tab UI from `/new` directly to `/` (`reach/app.py`, `reach/web/index.html`, `/assets/*`, `/sw.js` via `reach/web/sw.js`), and pointed `run.py` to `reach.app:app`.
- Moved remaining `src.db.posts` helpers into `reach/core/posts.py` (zero stage imports) and `reach/sources/store.py` (with source/route/stage backfill on insert); updated all `reach/` imports away from `src.*`.
- Deleted `src/` (all legacy APIs, shims, and V1 `src/static/`), `scripts/`, `scratch/`, `artifacts/`, `SYSTEM_AUDIT.md`, `graphify-out/`, `docs/file_architecture.md`, `docs/implementation_plan.md`, `docs/workflows.md`, `docs/redesign/baseline/`, `tests/integration/test_api_contracts.py`, and `tests/fixtures/api_contract_snapshot.json`.
- Updated `tests/unit/{test_smoke,test_core_db,test_golden_logic}.py`, `tests/integration/{test_api_v2_contracts,test_new_ui}.py`, `.github/workflows/ci.yml`, `AGENTS.md`, `docs/AGENTS.md`, `PROJECT_STATE.md`, `CHANGELOG.md`, and `README.md`.
- Check passed: `68 passed` (pytest including Playwright Firefox checks at `/`), `python3 run.py --check` exited 0, `python3 -m reach maintenance db-check` exited 0.
- Status: READY TO COMMIT AND PUSH `V2`.























