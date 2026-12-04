# Reach — Living Project State & Architecture Ledger (PROJECT_STATE.md)

This living document tracks the active operational state, architectural milestones, system matrix, technical debt ledger, and ongoing maintenance tasks for Reach.

---

## 1. Project Overview

- **Repository**: Reach (`Byten/linkedInScrapper`)
- **System Purpose**: Autonomous multi-platform job crawler, generative AI outreach writer, LinkedIn Easy Apply manager, and automated Gmail dispatcher.
- **Active Branch**: `V2` (V2 simplified 5-tab UI at `/`, `/api/v2/*` backend in `reach/`, legacy `src/` & `scripts/` removed; `main` preserved untouched)
- **Primary Runtime**: Python 3.10+ / FastAPI / Playwright / PostgreSQL / Vanilla ES Modules / CSS Variables
- **Active Database**: `reach_dev` (Dry-run mode: `REACH_DRY_RUN=1`)

---

## 2. Milestone Roadmap & Status

| Milestone | Title | Status | Details |
| :--- | :--- | :--- | :--- |
| **M1** | Core Automation & Session Persistence | Complete | Playwright Firefox context, crawler scripts, PostgreSQL schema |
| **M2** | AI Screening & Gmail Dispatch | Complete | Web ChatGPT Custom GPT integration, spam filter, Gmail dispatch |
| **M3** | Sequential FIFO Task Queue & Analytics | Complete | Thread-safe `TaskManager`, live drawer terminal, real-time analytics |
| **M4** | Headless Mode Switch & Multi-Channel Alerts| Complete | 1-click headless toggle, root Service Worker push, audio chime |
| **M5** | Layout Ergonomics & Natural Scrolling | Complete | 100vh locked shell, 68px/270px collapsible sidebar, candidate cards |
| **M6** | Modular Static Asset Architecture | Complete | Decomposed 4,800-line CSS into 11 files & HTML into 8 partials |
| **M7** | Pinned Modal Layout & Safe Viewports | Complete | Pinned modal headers/footers with internal scrolling |
| **M8** | Full Codebase Modular Restructuring | Complete | Decoupled `src/api/`, `src/db/`, `src/services/`, `src/static/js/` |
| **M9** | LinkedIn Easy Apply & Screening Extraction | Complete | Multi-step Easy Apply runner, form extractor, 5-KPI ribbon |
| **M10** | Safe Human Pacing & Anti-Abuse Watchdog | Complete | 45-75s pacing, rate-limit banner auto-pause, health probes |
| **M11** | Screening Question & Answer Bank | Complete | Persistent `screening_question_bank` table, modal UI, auto-sync |
| **M12** | Activity Run Logs & Modern Dashboard | Complete | Activity logs table, retry engine, modernized overview cards |
| **M13** | Question Bank Dedicated Page & Enhancements| Complete | Dedicated question bank page, filtering dismissed roles, batch question management, ChatGPT question answering with DB First protocol, WTF abort safeguard, and batch answer automation script |
| **M14** | Indeed Job Portal & Apply Workspace | Complete | Autonomous Indeed discovery crawler, in-stream recruiter email harvesting, email filter & sort controls, 1-click Review & Drafts AI outreach generation, Question Bank option pills, and CAPTCHA safety detection |
| **M15** | Review & Drafts Redesign & Side Drawer | Complete | Full-width outreach history table showing generated and pending drafts, quick status filter pills, docked sticky right-side email window with independent scrolling, close/dismiss toggle, and 1-click generation |
| **M16** | Discovery Table Phone/Email & Dismissed Role Filtering | Complete | Contact Phone & Email columns on Discovered table, clickable recruiter preview modal trigger, phone extraction regex, and dismissed-role auto-filtering across discovery crawlers |
| **M17** | Discovered Drawer, ChatGPT Paste Fix & Unified Toolbar | Complete | Docked side detail drawer on Discovered table, ChatGPT premature send fix via synthetic paste, compact reasons dropdown with sneak peek, row 3 toolbar alignment with separator, active filter chips bar, and manual auto-dismiss execution |
| **M18** | Dismissed Roles Registry & Design Alignment | Complete | Dedicated PostgreSQL `dismissed_roles` table, auto-seeded 1,830 historical roles, developer title protection, REST API, canonical Reach `.toolbar` with source filter pills, `.table-card` wrapping `reach-table`, and full mobile/tablet responsive card transformations |
| **M19** | 3-Layer Dismissal Audit, Role Restoration & Anti-Blacklisting Safeguards | Complete | 3-layer audit restored 523 software/dev/cloud/AI roles from `dismissed_roles`, reinstated 102 blocked posts back to `DISCOVERED`, eliminated automatic title blacklisting on post rejection, added `is_protected_tech_role()` & `is_circumstantial_reason()` guards, and streamlined all 5 scrapers to check ONLY the preloaded `dismissed_roles` table with zero history queries |
| **M20** | Dual-Option Dismissal System (Dismiss Only vs. Blacklist Role) | Complete | Dual-choice dismissal options across individual rows and bulk selections across Discovered, Review, Easy Apply, and Indeed Apply workspaces |
| **M21** | Multi-Lane Parallel Processing & Hardware Strain Governor | Complete | Domain mutexes (`linkedin`, `indeed`, `ai_outreach`, `general`), PC strain governor with modes (`sequential`, `balanced`, `turbo`), native macOS memory guard, persistent queue auto-revival, isolated profile pools, and multi-active task drawer controls |
| **M22** | Interactive Queue Recovery & Real-Time Sync Settings | Complete | Preserved 99 tasks from interrupted sessions in quiet staging buffer, zero auto-dispatch on boot, in-flight task crash recovery, prompt active task completion cleanup, interactive `#modalQueueRecovery` dialog (Resume vs. Discard), RLock non-blocking resume fix, immediate unclickable resume button safeguard, default Easy Apply (Ready) tab selection, batch dismissal selection fix, on-demand ChatGPT/Gmail session handling (zero false warnings), Settings status polling interval (1s-30s), Page Visibility background throttling, and 200-line DOM terminal capping |
| **M23** | System Rebuild — Stage 0: Site Prep & Baselines | Complete | Database branch `reach_dev`, dev Firefox profile, `REACH_DRY_RUN=1` guards, 9-screen baseline snapshots, OpenAPI schema, audit gaps closed, ADR 0003 accepted |
| **M24** | System Rebuild — Stage 1: Foundation Tests | Complete | Test setup (`pytest`, `requirements-dev.txt`), 300-post fixtures, pure logic golden tests with URL idempotence, offline selector tests, API contract snapshot (21 GET routes), `run.py --check`, CI matrix |
| **M25** | System Rebuild — Stage 2: Core Frame | Complete | `reach/` skeleton package, `core/text.py` with canonical regex/URL rules, `core/db.py` connection pool & migration runner (`0001_baseline.sql`), `core/config.py` single source of truth in DB, `core/browser.py` OS app-data profile & DOM URL extraction |
| **M26** | System Rebuild — Stage 3: Wiring & Plumbing | Complete | Post table expansion (`source`, `route`, `stage`), `set_stage()` dual-write with 0 mismatches, question bank tombstones as single source of truth, `tasks` table migration & `activity_logs` view, single-worker sequential database queue engine in `reach/core/queue.py`, legacy queue and multi-lane toggle removal |
| **M27** | System Rebuild — Stage 4: Pipeline Stages | Complete | Moved screening, sources, track, outreach, apply, Question Bank & runners into `reach/{screening,sources,outreach,apply,track}/`; shared `form_filler` widgets; removed stage `__init__` re-exports; converted all `src/services/*.py` to pure import shims; verified `REACH_DRY_RUN=1` and 55 pytest checks |
| **M28** | System Rebuild — Stage 5: Roof and Doors (API v2 & CLI) | Complete | Mapped all 78 baseline routes; implemented 5 `/api/v2` routers (`jobs`, `outreach`, `apply`, `activity`, `settings` = 52 endpoints across 48 paths); registered all 15 runners cleanly; built stdlib `argparse` CLI (`reach/cli.py`, `cli.py`); retired 24 legacy scripts in `scripts/`; verified with 68 pytest checks |
| **M29** | V2 Cutover & Legacy Cleanup (`V2` branch) | Complete | Promoted rebuilt 5-tab UI from `/new` to `/`, moved FastAPI root to `reach/app.py` and posts DB/store to `reach/core/posts.py` & `reach/sources/store.py`, removed `src/`, `scripts/`, `scratch/`, `artifacts/`, legacy `/api/*` tests/docs, preserving `main` untouched |

---

## 3. Subsystem Architecture Matrix

| Layer | Primary Files | Responsibilities |
| :--- | :--- | :--- |
| **App & REST API v2** | `reach/app.py`, `reach/api/{jobs,outreach,apply,activity,settings}.py` | FastAPI root serving `/`, `/assets`, `/sw.js`, and 5 `/api/v2/*` routers |
| **Core Infrastructure** | `reach/core/{config,db,posts,text,browser,queue}.py` | Settings in DB, pooled PostgreSQL & migrations, posts CRUD, canonical text rules, Firefox profile & DOM extractors, sequential task queue |
| **Pipeline Stages** | `reach/{screening,sources,outreach,apply,track}/*.py` | Job-seeker/spam/role screening, multi-source crawlers + `store.py`, ChatGPT + Gmail outreach, Easy Apply/Indeed/Question Bank, activity logs/analytics/health |
| **Unified CLI** | `reach/cli.py`, `cli.py` | Argparse subcommands (`crawl`, `apply`, `pipeline`, `login`, `answer-questions`, `maintenance`) |
| **Frontend Workspace (`reach/web/`)** | `index.html`, `sw.js`, `core.{css,js}`, `partials/{jobs,outreach,apply,activity,settings}.html`, `{jobs,outreach,apply,activity,settings}.{css,js}` | 5-tab V2 dark UI at `/`, 4-KPI strip, sequential task drawer, Web Push notifications |

---

## 4. Technical Debt Ledger (`ponytail-debt`)

*Record deliberate simplifications marked with `shortcut:` or `ponytail:` comments here.*

| ID | Location | Shortcut Description | Planned Resolution |
| :--- | :--- | :--- | :--- |
| *None* | Workspace | Clean initial ledger established with Byten governance setup | Log newly introduced deliberate shortcuts here |

---

## 5. Maintenance Checklist

- [ ] Run `npx impeccable detect` before presenting major UI changes.
- [ ] Evaluate new features against Ponytail's 7-Step Necessity Ladder.
- [ ] Keep `CHANGELOG.md` updated under `## [Unreleased]`.
- [ ] Record structural architectural changes in `docs/adr/`.
- [ ] Run `graphify update .` after modifying codebase symbols or directory structure.
