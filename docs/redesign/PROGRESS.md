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





