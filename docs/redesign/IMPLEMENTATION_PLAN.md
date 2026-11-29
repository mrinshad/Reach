# Reach — Implementation Plan

Nov 29, 2026 · @byten

This plan builds the Redesign Plan in 9 stages and about 50 small steps. Each step leaves the app working, and each stage ends with an inspection that must pass before the next begins.

## Building rules

Most rebuild bugs come from changing too much at once, so every step follows these 8 rules. The Redesign Plan says *what* to build; this plan says *in what order* and *how to check it*.

1. **One step, one commit set.** Never mix two steps. Each step is small enough to review in one sitting.
2. **Move first, change later.** Moving code and changing its behaviour never happen in the same step.
3. **Test before you touch.** Golden tests are written against the *old* code first, and the moved code must pass the same tests.
4. **Always runnable.** After every step the app starts and the smoke check passes. If not, revert that step; don't patch forward.
5. **Never against live data.** All development uses the `reach_dev` database and dry-run mode, which never clicks Send or Submit.
6. **Old and new side by side.** New code runs behind a flag or a new route. Switch over, watch it, then delete the old code in a later step.
7. **Expand, migrate, contract.** For the database: add new columns, keep both in sync, switch readers, and only then drop the old ones.
8. **Stop and ask.** If golden tests disagree, a feature has no home in the Feature map, or a step needs a decision the Redesign Plan doesn't cover, the agent stops and asks you.

## At a glance

&#91;embedded content: Build order · 9 stages, each with an inspection gate\]

Read it top to bottom, like building from the ground up. Stages 0 to 7 happen on `reach_dev` while you keep job-hunting on the old app; Stage 8 is the one moment you switch.

## Stage 0 · Site prep

Before any code moves, make it impossible to lose data or send a real email by accident.

1. **0.1 Branch and tag.** Tag the current state `pre-redesign`, then branch `redesign`.
   - Check: `git checkout pre-redesign` runs the old app.
2. **0.2 Dev database.** `pg_dump` the live DB, restore it as `reach_dev`, and point `.env` at it during development.
   - Check: row counts per table match live exactly.
3. **0.3 Dev browser profile.** Copy (never move) `~/.playwright_firefox_profile` to a dev profile so logins still work.
   - Check: a headed launch of the dev profile shows LinkedIn, Gmail and ChatGPT logged in.
4. **0.4 Dry-run switch.** Add `REACH_DRY_RUN=1`. Gmail stops before Send, Easy Apply and Indeed stop before Submit, and each logs "would send" or "would submit". ChatGPT and crawling still run.
   - Check: one dry-run send leaves Gmail's Sent folder unchanged.
5. **0.5 Baseline record.** Save to `docs/redesign/baseline/`: counts per status and category, the route list from `/openapi.json`, a screenshot of every screen, and a click count for each of the 7 TUTORIAL journeys.
   - Check: the folder exists and you've reviewed it.
6. **0.6 Close the audit gaps.** Confirm whether the "Answer with AI" button, `/api/notifications` and the `src/*.py` shims exist, and write the answers into the baseline.
7. **0.7 ADR 0003.** Record "Simplified pipeline architecture", replacing ADR 0002.

**Inspection 0:** backup restores, dry-run proven, baseline saved.

## Stage 1 · Foundation

Tests are the foundation: they let every later step prove it changed nothing by accident. All of them run against the *old* code first.

1. **1.1 Test setup.** Add `pytest` with `tests/unit`, `tests/fixtures` and `tests/integration`. One command runs everything.
2. **1.2 Sample data.** Export about 300 real post texts from `reach_dev` (a mix of sources, statuses and spam) to `tests/fixtures/posts.json`. Keep it git-ignored if private.
3. **1.3 Golden tests for pure logic.** Run each function below over the sample data and save its output as the expected answer:
   - All 6 email regexes, the phone extractor and the experience parser
   - Spam check, `is_protected_tech_role`, `is_circumstantial_reason`, the job-seeker filter
   - URL canonicalisers (all 4), `parse_email_response`, `is_valid_email_draft`, `clean_chatgpt_answer`, `match_option_to_answer`
   - Where the 6 regexes or 4 URL cleaners disagree, list the differences and decide one behaviour with the user before Stage 2.
4. **1.4 Page snapshots.** Save the HTML of a LinkedIn feed card, a job card, each Easy Apply modal step you can capture, an Indeed SmartApply page, a ChatGPT reply and Gmail compose. Selector tests load them with `page.set_content`, so they run offline.
5. **1.5 API contract snapshot.** One test calls every current route on `reach_dev` and records the status code and response shape.
6. **1.6 CI matrix.** GitHub Actions on macOS, Windows and Ubuntu: unit tests, offline selector tests, and a start-up check (`python run.py --check` boots, opens the DB and exits). Postgres runs as a service on Ubuntu.

**Inspection 1:** every test is green on the *old* code on all 3 operating systems. Platform-specific failures (like `vm_stat`) are expected; mark them as known-fail, to be fixed in Stage 2.

## Stage 2 · Frame

The frame is the `core/` layer that everything else stands on. The new `reach/` package is built next to `src/`, and old code is pointed at it piece by piece.

1. **2.1 Skeleton.** Create `reach/` with the folders from the Redesign Plan, all empty. Add an import-direction test that fails if `core/` imports from a stage folder, or a stage imports from `api/` or `cli`.
   - Check: the test passes, and the app is unchanged.
2. **2.2 `core/text.py`.** One email regex, one phone extractor, one URL canonicaliser, one reason cleaner, using the behaviour agreed in 1.3. Then replace the 6 + 4 old copies with imports from it.
   - Check: golden tests pass (or match the agreed differences); grep finds one email regex.
3. **2.3 `core/db.py` + migrations.** A connection pool and a migration runner: numbered SQL files in `migrations/`, tracked in a `schema_migrations` table. Today's auto-migrations in `init_db` become `0001_baseline.sql`, written so it is safe to re-run.
   - Check: running it on a fresh DB and on `reach_dev` gives identical schemas.
4. **2.4 `core/config.py`.** The database is the only store. On first run, seed `settings` from `config.json` and set `settings.seeded = true`. Merge `headless` and `headless_mode` into one key. Every reader goes through `get_setting()`.
   - Check: editing `config.json` after seeding changes nothing; the Settings modal still saves.
5. **2.5 `core/browser.py`.** One Firefox profile in the OS app-data folder (macOS `~/Library/Application Support/Reach`, Windows `%APPDATA%\Reach`, Linux `~/.local/share/reach`). On first run, copy the old profile there. Clean stale locks the same way on every OS. Read post links from the page instead of `pbpaste`.
   - Check: CI launches Firefox headless on all 3 OS; a headed launch on your Mac is still logged in.

**Inspection 2:** all tests green on all 3 operating systems with no known-fails left; the app works exactly as before.

## Stage 3 · Wiring and plumbing

The database and the queue run through every room, so they're laid in before the walls. Old columns stay in place until Stage 7.

1. **3.1 Expand the jobs table.** Migration `0002` adds `source`, `route` and `stage` and fills them using the mapping in the Redesign Plan.
   - Check: counts per old status equal counts per new stage, as in the 0.5 baseline.
2. **3.2 Dual-write.** Every status change goes through one helper, `set_stage()`, that writes both the old and new columns. Grep for raw `UPDATE posts SET status` and route each one through the helper.
   - Check: a consistency query (old status vs new stage) returns 0 mismatches. It runs as a test and on every app start.
3. **3.3 Question Bank, one store.** Migration `0003` turns tombstones into `status = 'DELETED'` rows. Compare the `settings.screening_question_bank` blob with the table; once they match, stop writing the blob (reads still fall back to it).
   - Check: the Question Bank page shows the same answers and counts as the baseline.
4. **3.4 Tasks table.** Migration `0004` renames `activity_logs` to `tasks`, adds a `queued` status and a `runner` column, and creates an `activity_logs` view so old code keeps reading.
   - Check: the Activity Logs page is unchanged.
5. **3.5 New queue behind a flag.** `core/queue.py`: one worker, tasks stored as `tasks` rows, a registry from runner name to function. It runs the *existing* runner functions. Flag: `REACH_QUEUE=new`.
   - Check (tests): enqueue, cancel, pause and resume, one task at a time, the start-up clean-ups, and the recovery dialog after a simulated crash (rows left `running`). The double-click guard still works.
6. **3.6 Switch and soak.** Make the new queue the default. Run a day of normal dry-run work through it: crawls, drafts, sends, applies.
   - Check: no stuck or ghost tasks; recovery works after killing the server.
7. **3.7 Remove the old queue.** Delete `TaskManager`, lanes, modes, the memory check, both JSON files and the `task_queue_recovery` setting.
   - Check: grep finds no `vm_stat`, `concurrency_mode` or `.task_queue_`.

**Inspection 3:** the dual-write check shows 0 mismatches, the new queue is the only queue, and the 7 journeys pass.

## Stage 4 · Rooms

Each room is one stage folder. They're built from lowest risk to highest: pure logic first, browser automation last. For every move, the old module becomes a one-line import of the new one, so nothing that calls it breaks.

1. **4.1 `screening/`.** Move the job-seeker filter, spam check, dismissed roles and guards, and the experience parser.
   - Check: golden tests pass unchanged.
2. **4.2 `track/`.** Move the analytics, activity history and health queries.
   - Check: `/api/analytics` and `/api/stats` return the same JSON as before for the same database.
3. **4.3 `sources/`, one crawler per step**, in this order: Infopark, LinkedIn posts, LinkedIn jobs, Indeed. Where both a script and a service exist, start from the service and *diff the script* for fixes it has that the service doesn't; list them and carry them over. Then build `registry.py`.
   - Check per crawler: the offline snapshot test passes, and a real 1-cycle dry crawl with the same query gives the same fields as the old crawler.
4. **4.4 `outreach/`.** Move the ChatGPT writer, Gmail sender, and `limits.py` (30-day cooldown, daily cap, pacing). The continuous pipeline's own counter is switched to `limits.py`.
   - Check: 3 drafts generated on `reach_dev` match the old format; a dry-run send passes the cooldown and attachment steps.
5. **4.5 `apply/`, the riskiest move, in 3 separate steps:**
   - a. Move `easy_apply_service.py` into `apply/` without changing it.
   - b. Pull the form handling (text, number, select, radio, checkbox, multi-step navigation) out into `form_filler.py`, then make Indeed use it too.
   - c. Split the rest into `easy_apply.py` (crawl + apply loop) and `rate_limit.py`.
   - Check after each: modal snapshot tests pass; a dry-run apply on 3 real jobs stops at Submit; new questions land in `screening_questions` exactly as before.
6. **4.6 `question_bank.py`.** One function answers pending questions with ChatGPT (DB-first). The UI button and the CLI both call it.
   - Check: on a copy of 5 pending questions, existing answers are untouched.

**Inspection 4:** no Python file over about 800 lines, each crawler and form routine exists once, `src/services/` holds only one-line imports, and the 7 journeys pass.

## Stage 5 · Roof and doors

The API and the CLI are the doors into the house. The new API is built next to the old one (under `/api/v2`), so the current UI keeps working until Stage 6 replaces it.

1. **5.1 Route map.** A table mapping each of the 78 old routes to its new route, or to "merged into X". Single and batch pairs become one batch route.
   - Check: every old route has a row; you approve the table.
2. **5.2 New routers.** `api/v2/jobs`, `outreach`, `apply`, `activity`, `settings`. Each reads and writes `stage`, never the old `status`. Pydantic models live next to their router.
   - Check: a contract test for every new route; `/docs` lists them clearly grouped.
3. **5.3 CLI.** `cli.py` uses the standard-library `argparse`, with `reach crawl <source>`, `reach apply`, `reach pipeline`, `reach login <service>`, `reach answer-questions` and `reach maintenance <task>`. It calls the same stage functions the API uses.
   - Check: `reach crawl infopark --dry-run` and `reach pipeline --dry-run` work; `reach login gmail` opens a headed window on the shared profile.
4. **5.4 Retire the scripts.** For each of the 21 scripts, note its CLI replacement or why it's gone, then delete it. This includes `test_firefox_chatgpt.py`, now replaced by `reach login`.
   - Check: `scripts/` holds nothing the plan didn't keep.

**Inspection 5:** both the old and v2 APIs pass their contract tests, the CLI covers every retired script, and the old UI still works.

## Stage 6 · Interior

The new UI is built at `/new` while the old one stays at `/`, so you can use Reach normally the whole time. Tabs are built in daily-use order, so the parts you rely on most get tested longest.

1. **6.1 Shell.** `core.css` (carry over the tokens from `variables.css`), `core.js` (API wrapper, state, helpers, polling with background throttle), the top strip, the task drawer, the recovery dialog, and the bell with sound (no service worker).
   - Check: the shell loads on desktop and phone; the drawer shows live tasks from the new queue.
2. **6.2 Jobs tab.** The table, filters, crawl menu, Add JD, and the shared dismiss dialog.
3. **6.3 Outreach tab.** Draft list, review drawer (generate, edit, clean, send, open in Gmail), Direct Outreach, Sent filter.
4. **6.4 Apply tab.** Easy Apply list, batch apply, Rerun Screened, bulk CSV, rate-limit banner, the Questions sub-view, and Indeed behind the Experimental switch.
5. **6.5 Activity tab.** Task history and logs with retry, sent / applied / dismissed with restore, analytics charts.
6. **6.6 Settings tab.** Resume, login buttons per service, ChatGPT URLs, pacing, headless, polling, Dismissed Roles.
   - Check for 6.2 to 6.6: every Feature map row for that tab works, and its TUTORIAL journey passes with the same or fewer clicks than the baseline.
7. **6.7 Screen sizes.** Check every tab at 1440, 1024, 768 and 390 px wide.
8. **6.8 Clear the old service worker.** On first load, the new UI unregisters any old `sw.js`. Without this, browsers may keep serving the old cached UI.
   - Check: a browser that used the old UI shows the new one after one reload.
9. **6.9 Switch.** `/` serves the new UI; the old one moves to `/legacy` for a week of daily dry-run use on `reach_dev`.

**Inspection 6:** all 7 journeys pass on the new UI, a week passes with no need to open `/legacy`, and nothing calls the old API.

## Stage 7 · Finishing

With the new house working, the scaffolding comes down. Each removal is its own step, so any one can be reverted alone.

1. **7.1 Contract the database.** Migration `0005` drops `status`, `category`, `approved_at` and `is_dismissed`, the `screening_question_bank` and recovery settings, and the `activity_logs` view. Before it runs, grep must find no reader of any of them.
   - Check: the app runs; the 0.5 baseline counts are still explained by the new `stage` counts.
2. **7.2 Remove old code.** The old API routes, `/legacy`, the `src/` import stubs, `src/static/`, and the dual-write helper's old-column half.
   - Check: CI is green on all 3 OS; `src/` is gone.
3. **7.3 Rewrite the docs.** README (setup with `reach login`), FEATURES.md (organised by the 5 tabs), TUTORIAL.md (the 7 journeys on the new screens), the AGENTS.md files, PROJECT\_STATE.md and CHANGELOG.md. Retire `file_architecture.md`; mark ADR 0002 as superseded.
   - Check: no doc mentions lanes, Turbo, `config.json` as the store, `/legacy`, or a deleted file.

**Inspection 7:** the Definition of done from the Redesign Plan is fully ticked on `reach_dev`.

## Stage 8 · Move-in

Until now you've kept job-hunting on the old app (tag `pre-redesign`) against the live database; development used `reach_dev`, refreshed from live once a week. Move-in switches you over in one sitting.

1. **8.1 Fresh-install test.** On a clean machine or VM per OS, follow only the new README: install, `reach login`, one dry crawl.
2. **8.2 Final backup.** Stop the old app, `pg_dump` the live DB, and keep the dump plus the old Firefox profile for 2 weeks.
3. **8.3 Migrate live.** Run migrations `0001` to `0005` on the live DB and compare the counts per stage with the counts per old status.
4. **8.4 First real run, kept small.** Turn dry-run off. 1 crawl, 3 emails, 2 applies, watching the drawer and logs.
5. **8.5 Normal use.** Back to your usual volume. Check the Activity tab daily for the first week.

**Rollback, if something serious breaks in the first 2 weeks:** stop the app, restore the 8.2 dump, `git checkout pre-redesign`, restore the old profile folder. That takes about 10 minutes. Work done after move-in (sends, applies) is lost from the database but is still in Gmail and LinkedIn.

## Handing a step to an agent

Give the agent one step at a time with this prompt. Fill in the step number and paste the step's text from this plan.

```markdown
You are implementing ONE step of the Reach rebuild.

Sources of truth (read before starting):
- Reach — Redesign Plan (what to build)
- Reach — Implementation Plan (order and checks)
- SYSTEM_AUDIT.md (how the system works today)

Step: <number and title>
<paste the step text and its Check line>

Rules:
1. Do only this step. Do not start the next one.
2. Move first, change later: do not change behaviour while moving code.
3. Use the reach_dev database and REACH_DRY_RUN=1. Never send, submit or touch live data.
4. Run the full test suite before and after. All tests must pass.
5. The app must start and the smoke check must pass when you finish.
6. If a test disagrees, a feature has no home in the Feature map, or a decision is needed that the plans do not cover: STOP and ask me.
7. Do not commit until I say so.

When done, report:
- Files added / changed / deleted
- Test results before and after
- The Check result, with evidence (command output, counts or screenshots)
- Anything surprising, and anything you were unsure about
- A CHANGELOG entry draft
```

At the end of each stage, run the Inspection yourself (or with a fresh agent that didn't write the code), then tag it `stage-N-done` before starting the next stage. Each tag is a safe point to return to.
