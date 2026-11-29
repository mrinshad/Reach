# Reach — Redesign Plan

Nov 29, 2026 · @byten

## Goal

Reach becomes one pipeline (find, screen, act, track) with every feature kept, 5 screens instead of 9, and every rule written in exactly one place.

Six principles guide every change:

1. **One place per thing.** Each regex, setting, crawler and rule exists once. No copies in scripts, no re-export shims.
2. **One pipeline.** Every feature belongs to one of four stages: Find, Screen, Act, Track.
3. **One queue, one browser.** Tasks run one at a time in a single Firefox profile.
4. **The database is the truth.** Settings, queue state and question answers live in Postgres, not in JSON files.
5. **Main path first.** Daily features (outreach, LinkedIn posts, Easy Apply) sit up front. Rarely used ones are tucked away, never deleted.
6. **Runs anywhere.** macOS, Windows and Linux, with no OS-specific commands.

## Decisions already made

These are settled and are not reopened during the rebuild.

| Topic | Decision | Why |
| --- | --- | --- |
| Platforms | macOS, Windows and Linux | User requirement |
| Concurrency | One sequential queue, one Firefox profile; each task still tagged with its platform | All 1,511 logged tasks ran one at a time; `concurrency_mode` was never set |
| Balanced/Turbo modes and the memory check | Removed | Never used; the memory check only worked on macOS |
| Main features | Email outreach, LinkedIn posts, Easy Apply | Usage data: 1,021 emails sent, 1,275 crawler runs |
| Secondary features | Infopark (crawler menu), Indeed Apply (Experimental), continuous pipeline (CLI only), analytics (not the home screen) | Infopark ran once; Indeed never completed an application |
| Notifications | In-app bell plus sound; no service worker | Push was never wired up and needs https anyway |
| Scripts | Thin CLI wrappers around the services | Removes about 1,500 duplicated lines |
| Settings | Database is the only store; `config.json` seeds defaults on first run | Ends the two-source conflict |
| Dead code | Deleted, recoverable from git | Chrome CDP, `ats/` leftovers, one-off scripts |
| Follow-up emails | Later, not in this rebuild | Keeps scope tight |
| Platform terms-of-service risk | Accepted by the user as is | User decision |
| Tooling folders | `.agents/` and `graphify-out/` are out of scope | 836 files, none imported by the app |

## How it fits together

Each stage has one tab and one code folder; Settings sits beside the pipeline, not in it.

&#91;embedded content: Reach pipeline · 4 stages, 2 routes, 1 shared core\]

A job enters at Find, is filtered automatically at Screen, goes out by email or by form at Act, and lands in Track. All of it runs through the same queue and browser.

## Backend structure

The folders follow the pipeline, so finding code means knowing which stage it belongs to. `automation_tasks.py` (2,223 lines), `easy_apply_service.py` (2,573) and `indeed_apply_service.py` (1,804) are split along these lines.

| Folder | What lives there | Replaces |
| --- | --- | --- |
| `core/` | `queue.py` (sequential queue + crash recovery), `browser.py` (one Firefox profile, per-OS path, headless flag), `config.py` (settings from DB), `db.py` (pool + migrations), `text.py` (email, phone, URL and reason helpers, one copy each) | Queue half of `automation_tasks.py`, `firefox_connector.py`, `config.py`, `connection.py`, 6 email regexes, 4 URL cleaners |
| `sources/` | One file per crawler (`linkedin_posts`, `linkedin_jobs`, `indeed`, `infopark`) + `registry.py` | `scripts/*_search.py`, crawler halves of both apply services, `SCRAPER_REGISTRY` |
| `screening/` | Job-seeker filter, spam check, dismissed roles + tech-role guard, experience parser | Rules spread across `db/posts.py`, `db/dismissed_roles.py`, `experience_extractor.py` |
| `outreach/` | `chatgpt.py` (draft writer + question answerer), `gmail.py` (compose + send), `limits.py` (30-day cooldown, daily cap, pacing) | `chatgpt_service.py`, `gmail_service.py`, runner half of `automation_tasks.py` |
| `apply/` | `form_filler.py` (shared by LinkedIn and Indeed), `easy_apply.py`, `indeed_apply.py`, `question_bank.py`, `rate_limit.py` | Form logic duplicated in both apply services, `question_bank_service.py` |
| `track/` | Activity history, analytics queries, health check | `db/analytics.py`, `db/activity_logs.py`, `health_service.py`, `timing_service.py` |
| `api/` | One router per screen: `jobs`, `outreach`, `apply`, `activity`, `settings` | 5 routers organised by table, not by screen |
| `cli.py` | `reach crawl`, `reach apply`, `reach pipeline`, `reach login`, `reach answer-questions`, `reach maintenance` | 21 scripts in `scripts/` |
| `web/` | The frontend (see New UI) | `src/static/` |

Four rules keep it that way:

- Dependencies point one way: `api` and `cli` call stages, stages call `core`, `core` calls nothing above it. This ends the `config` ↔ `db` loop.
- A single action and a batch action are one endpoint; a single item is a batch of one. This merges about 10 route pairs (`status` / `status-batch`, `reject` / `reject-batch`, …).
- No `__init__.py` re-exports; import from the real module.
- No file over about 800 lines; past that, split by responsibility.

## Data model

The five tables stay, but each job now has three clear fields (where it came from, how it will be acted on, and where it stands) instead of one overloaded `status`.

**Jobs (`posts`)**: replace `category` + `status` with:

- `source`: `linkedin_posts`, `linkedin_jobs`, `indeed`, `infopark`, `manual`, `direct`
- `route`: `email`, `easy_apply`, `indeed_apply`, `portal` (links only, no email)
- `stage`: one list for all routes, mapped from today's statuses:

| Today's status | New stage | Meaning |
| --- | --- | --- |
| `DISCOVERED`, `SELECTED`, `GENERATING_EMAIL` | `new` | Waiting for action |
| `EMAIL_GENERATED` | `drafted` | Draft ready for review |
| `REQUIRES_QUESTIONNAIRE` | `needs_answers` | Blocked on Question Bank answers |
| `SENT` | `sent` | Email delivered |
| `APPLIED` | `applied` | Form submitted |
| `NOT_FOUND` | `external` | Redirected to an outside careers site |
| `REJECTED` | `dismissed` | Skipped, with `rejection_reason`; spam stays a flag |

**Removed duplicates:**

- `posts.approved_at`: never written. Drop it.
- `posts.is_dismissed`: same as `stage = dismissed`. Drop it.
- `settings.screening_question_bank`: a JSON copy of `screening_questions`. Drop it.
- `settings.deleted_screening_questions`: becomes `status = 'DELETED'` on the question row.
- `config.json` keys: read once to seed `settings`, then ignored. `headless` and `headless_mode` merge into `headless`.

**Queue and history become one table.** `activity_logs` becomes `tasks`, with statuses `queued`, `running`, `done`, `failed`, `stopped`. The queue is the `queued` rows; crash recovery is "rows left `queued` or `running` at boot". This deletes `.task_queue_backup.json`, `.task_queue_recovery.json` and the `task_queue_recovery` setting, while keeping the recovery dialog, the interrupted badge and in-place retry.

**Migration:** one idempotent script, run after a full `pg_dump` backup. It adds the new columns, fills them from the mapping above, verifies the row counts match, and only then drops the old columns.

## New UI

Nine tabs become five, one per pipeline stage, and Reach opens on Jobs instead of Analytics.

| Tab | Stage | What's in it | Absorbs today's |
| --- | --- | --- | --- |
| **Jobs** (home) | Find + Screen | One table of every job, with filters for source, route, stage, experience and location. The only crawl launcher (source menu: LinkedIn posts, LinkedIn jobs, Infopark, Indeed under Experimental). Add JD. Dismiss / Dismiss & block title. | Discovered, Crawlers tab, sidebar crawler card |
| **Outreach** | Act (email) | Draft list + review drawer: generate, edit, clean, send, open in Gmail. Direct Outreach button. Sent filter. | Review & Drafts, the email half of Sent & History |
| **Apply** | Act (forms) | Easy Apply list with the Ready default, apply / batch apply, Rerun Screened, bulk CSV search, rate-limit banner. Question Bank as a sub-view. Indeed Apply behind an Experimental switch. | Easy Apply, Indeed Apply, Question Bank |
| **Activity** | Track | Task history + logs + retry, all sent / applied / dismissed items with restore, and the analytics charts. | Sent & History, Analytics |
| **Settings** | — | Resume, logins (one button per service), ChatGPT URLs, pacing, headless, polling interval, Dismissed Roles list. | Settings modal, Dismissed Roles tab, sidebar footer toggles |

Three elements stay on every screen:

- **Top strip:** 4 numbers (sent today, drafts ready, needs answers, tasks queued), the bell, and the headless toggle. This replaces the analytics landing page.
- **Task drawer:** one list of running and queued tasks with cancel, pause and logs. No mode switcher.
- **Recovery dialog:** unchanged in behaviour, now fed from the `tasks` table.

Frontend files shrink to match: one partial, one JS module and one CSS file per tab, plus shared `core.css` and `core.js`. That's about 15 files instead of about 45.

## Feature map

Every feature in FEATURES.md and SYSTEM\_AUDIT.md has a home; none is dropped. "Kept" means the behaviour is unchanged and only the code moves.

| Feature | New home (screen · code) | Change |
| --- | --- | --- |
| LinkedIn post crawler + 90s watchdog | Jobs · `sources/linkedin_posts` | Kept; reads the post link from the page, not the clipboard |
| LinkedIn jobs crawler | Jobs / Apply · `sources/linkedin_jobs` | One copy instead of script + service |
| Indeed crawler + email harvesting + salary | Jobs (Experimental) · `sources/indeed` | One copy |
| Infopark crawler | Jobs crawl menu · `sources/infopark` | Kept |
| Bulk search / CSV import | Apply · `sources/registry` | Works for any crawler, not just Easy Apply |
| Manual JD (Add JD) | Jobs · `api/jobs` | Kept |
| Direct Outreach | Outreach · `outreach/` | Kept |
| Job-seeker filter, spam check, experience parser, phone/email extraction | Automatic · `screening/`, `core/text` | One regex set |
| Dismiss only / Dismiss & block title, tech-role and reason guards | Every list · `screening/dismissed` | One shared dismiss dialog |
| Dismissed Roles registry, sync from history | Settings · `screening/dismissed` | Kept |
| ChatGPT draft writer, artifact stripping, unsuitable-JD rejection | Outreach · `outreach/chatgpt` | Kept |
| Review drawer, Generate Mail from JD, Clean | Outreach | Kept |
| Gmail send / Open in Gmail, resume attach, 30-day cooldown, pacing | Outreach · `outreach/gmail`, `outreach/limits` | Kept |
| Continuous pipeline (480/day) | CLI · `reach pipeline` | Uses `outreach/limits` instead of its own counter |
| Easy Apply engine, pacing profiles, rate-limit banner | Apply · `apply/easy_apply`, `apply/rate_limit` | Form logic moved to the shared `form_filler` |
| Rerun Screened | Apply | Kept (`stage = needs_answers`) |
| Indeed Apply | Apply (Experimental) · `apply/indeed_apply` | Uses the shared `form_filler` |
| Question Bank: inline edit, filters, batch delete / category | Apply › Questions · `apply/question_bank` | Table only, no JSON copy |
| AI answers (DB-first), feed approved answers, sync | Apply › Questions button + `reach answer-questions` | One code path for the button and the CLI |
| Task queue, cancel / pause, terminal logs (200-line cap) | Task drawer · `core/queue` | Sequential only |
| Crash recovery, interrupted badge, single-click guard | Recovery dialog · `core/queue` | Backed by the `tasks` table |
| Activity logs, in-place retry, re-execute | Activity · `track/` | Kept |
| Analytics charts | Activity · `track/analytics` | Moved off the home screen |
| Top KPI counters | Top strip | Cut to 4 numbers |
| Session health | Settings logins + top strip dot · `track/health` | Kept |
| Login to services | Settings · `reach login` | New proper feature; replaces `test_firefox_chatgpt.py` |
| Headless toggle | Top strip | One setting key |
| Polling interval + background throttle | Settings | Kept |
| Bell, sound, undo links | Top strip | Service worker removed |
| Resume upload | Settings | Kept |
| Mobile access over Wi-Fi, responsive layout | Everywhere | Kept |
| Startup clean-up of stuck posts and logs | `core/queue` on boot | Kept |

## Rebuild phases

The rebuild is 9 phases, done in order on one branch. The app must start and pass the smoke check (the 7 TUTORIAL.md journeys) at the end of every phase. Each phase ends with a CHANGELOG entry, per ORCHESTRATION.md.

0. **Safety net.** Create a branch `redesign`, take a `pg_dump`, and write the 7-journey smoke checklist. Write ADR 0003 "Simplified pipeline architecture", which replaces ADR 0002.
   - Exit: backup restores cleanly on a scratch database.
1. **Verify and clean.** Check the three audit gaps: is "Answer with AI" a UI button, does `/api/notifications` exist, do the `src/*.py` shims exist. Delete dead code: `chrome_connector.py`, `test_cdp_connection.py`, `ats/` bytecode, `demo_pipeline_single_post.py`, the one-off migration scripts, `artifacts/scratch/`. Keep `test_firefox_chatgpt.py` until phase 6.
   - Exit: app runs; nothing imports a deleted file.
2. **Core layer.** Build `core/text.py` and point all 6 email regexes and 4 URL cleaners at it. Make settings DB-first. Build `core/browser.py` with one profile in a per-OS app-data folder and a one-time copy of the existing profile, so you keep your logins. Remove `pbpaste` and `vm_stat`.
   - Exit: grep finds one email regex; the app starts on Windows or Linux.
3. **Queue.** Write `core/queue.py`: sequential, backed by the `tasks` table, with recovery from leftover rows. Remove lanes, modes, the memory check and both JSON files.
   - Exit: kill the server mid-task; on restart the dialog shows the task as interrupted.
4. **Split services by stage.** Move crawlers to `sources/`, rules to `screening/`, ChatGPT and Gmail to `outreach/`, and forms to `apply/` with the shared `form_filler`. Break up the 3 large files.
   - Exit: no file over about 800 lines; each crawler exists once.
5. **Data migration.** Run the migration script for `source` / `route` / `stage`, the merged question bank, and the dropped columns.
   - Exit: row counts per old status equal the counts per new stage.
6. **CLI.** Build `cli.py` with the 6 commands, including `reach login`. Delete the replaced scripts, including `test_firefox_chatgpt.py`.
   - Exit: `reach crawl linkedin_posts` and `reach pipeline --dry-run` both work.
7. **API.** Organise routers by screen and merge single and batch routes. Keep request shapes simple and documented in `/docs`.
   - Exit: every frontend call hits a live route; the old route list is fully mapped.
8. **UI.** Build the 5 tabs, top strip, simplified drawer and settings page. Remove the service worker.
   - Exit: all 7 journeys pass with the new screens.
9. **Docs.** Rewrite README, FEATURES.md, TUTORIAL.md and the AGENTS.md files for the new layout. Retire `file_architecture.md` (the graph output covers it). Update PROJECT\_STATE.md.
   - Exit: no doc mentions lanes, Turbo, `config.json` as the store, or deleted files.

## Definition of done

The rebuild is done when every box below is ticked.

- [ ] Every row of the Feature map works on the new screens
- [ ] All 7 TUTORIAL.md journeys pass, each with the same or fewer clicks than today
- [ ] Starts, logs in and crawls on macOS, Windows and Linux
- [ ] One copy each of: email regex, URL cleaner, headless setting, crawler code
- [ ] No Python file over about 800 lines; no `__init__.py` re-exports
- [ ] Settings change only through the database; editing `config.json` after first run does nothing
- [ ] Killing the server mid-task brings up the recovery dialog on restart, with the task marked interrupted
- [ ] Migrated row counts match the old status counts exactly
- [ ] Docs describe only what exists

## Later, not in this rebuild

- Automated follow-up emails (Day 3 / Day 7) and recruiter-reply detection
- Parallel lanes, if one queue ever proves too slow (tasks are already tagged with their platform)
- New crawlers: Technopark, Naukri (one new file in `sources/` each)
- An optional ChatGPT API mode alongside the browser mode
