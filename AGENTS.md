# Engineering & Design System Guidelines

This workspace is governed by strict agent skillsets, design craft standards, code discipline, and change tracking.

## 1. Project Context & Authoritative Documents
- **Brand & Services**: docs/PRODUCT.md
- **User Tutorial & Walkthrough**: docs/TUTORIAL.md
- **Feature Catalog & Reference**: docs/FEATURES.md
- **Visual Design & Tokens**: docs/DESIGN.md
- **Agent Orchestration**: docs/ORCHESTRATION.md
- **Active State & Roadmap**: PROJECT_STATE.md
- **Version History & Changes**: CHANGELOG.md
- **Architecture Decisions**: docs/adr/
- **API v2 Route Map**: docs/redesign/route_map.md

## 2. Core Agent Rules
All agents operating in this workspace must respect the rules in `.agents/rules/`:
1. **UI & UX Craft** (`.agents/rules/ui-craft.md`): Reject generic "AI slop", unprompted gradients, low contrast, and unverified mockups.
2. **Code Discipline** (`.agents/rules/code-discipline.md`): Enforce the Ponytail 7-step Necessity Ladder. Rely on standard library and native features before adding packages.
3. **Change Tracking** (`.agents/rules/change-tracking.md`): Log modifications in CHANGELOG.md, keep PROJECT_STATE.md updated, and record ADRs for structural changes.

## 3. Available Skill Commands
- **UI Craft (Impeccable)**: `/audit`, `/critique`, `/polish`, `/typeset`, `/adapt`, `/bolder`, `/quieter`
- **UX Strategy (Intent)**: `/strategize`, `/wireframe`, `/articulate`, `/evaluate`, `/fortify`
- **Code Quality (Ponytail)**: `/ponytail`, `/ponytail-review`, `/ponytail-audit`, `/ponytail-debt`
- **Knowledge Graph (Graphify)**: `/graphify`, `/graphify update`
- **Change Management**: `/track-changes`

---

# Reach Codebase — Agent Navigation & Routing Guide (AGENTS.md)

This file is the primary directory and navigation guide for AI coding agents and pair programmers working in this repository.

> **CRITICAL DIRECTIVES FOR AGENTS**:
> - **DO NOT** hardcode routes outside `/api/v2/*` or re-introduce legacy `/api/*` / `src/` modules.
> - **DO NOT** read or duplicate large modules unnecessarily; edit the designated file under `reach/` or `reach/web/`.
> - **DO NOT** commit changes to git unless the user explicitly commands it.
> - **NO APPLY LINK BUTTON**: The user explicitly rolled back the apply link button. Do not add or restore apply link buttons.

---

## V2 Component-to-File Routing Matrix

| Feature / UI Component | HTML / Partial (`reach/web/`) | CSS (`reach/web/`) | JS (`reach/web/`) | Backend / API (`reach/`) |
|---|---|---|---|---|
| **App Shell, Top KPI Strip & Queue Drawer** | [`index.html`](file:///Users/apple/Byten/linkedInScrapper/reach/web/index.html) | [`tokens.css`](file:///Users/apple/Byten/linkedInScrapper/reach/web/tokens.css), [`components.css`](file:///Users/apple/Byten/linkedInScrapper/reach/web/components.css), [`core.css`](file:///Users/apple/Byten/linkedInScrapper/reach/web/core.css) | [`components.js`](file:///Users/apple/Byten/linkedInScrapper/reach/web/components.js), [`core.js`](file:///Users/apple/Byten/linkedInScrapper/reach/web/core.js) | [`app.py`](file:///Users/apple/Byten/linkedInScrapper/reach/app.py), [`core/queue.py`](file:///Users/apple/Byten/linkedInScrapper/reach/core/queue.py) |
| **Notifications & Push Service Worker** | [`index.html`](file:///Users/apple/Byten/linkedInScrapper/reach/web/index.html) | [`core.css`](file:///Users/apple/Byten/linkedInScrapper/reach/web/core.css) | [`core.js`](file:///Users/apple/Byten/linkedInScrapper/reach/web/core.js), [`sw.js`](file:///Users/apple/Byten/linkedInScrapper/reach/web/sw.js) | [`app.py`](file:///Users/apple/Byten/linkedInScrapper/reach/app.py) (`/sw.js`) |
| **Jobs Tab & Crawl Launcher** | [`partials/jobs.html`](file:///Users/apple/Byten/linkedInScrapper/reach/web/partials/jobs.html) | [`jobs.css`](file:///Users/apple/Byten/linkedInScrapper/reach/web/jobs.css) | [`jobs.js`](file:///Users/apple/Byten/linkedInScrapper/reach/web/jobs.js) | [`api/jobs.py`](file:///Users/apple/Byten/linkedInScrapper/reach/api/jobs.py), `reach/sources/*`, `reach/screening/*` |
| **Outreach Tab & Gmail Dispatch** | [`partials/outreach.html`](file:///Users/apple/Byten/linkedInScrapper/reach/web/partials/outreach.html) | [`outreach.css`](file:///Users/apple/Byten/linkedInScrapper/reach/web/outreach.css) | [`outreach.js`](file:///Users/apple/Byten/linkedInScrapper/reach/web/outreach.js) | [`api/outreach.py`](file:///Users/apple/Byten/linkedInScrapper/reach/api/outreach.py), `reach/outreach/*` |
| **Apply Tab (Easy Apply, Questions, Indeed)** | [`partials/apply.html`](file:///Users/apple/Byten/linkedInScrapper/reach/web/partials/apply.html) | [`apply.css`](file:///Users/apple/Byten/linkedInScrapper/reach/web/apply.css) | [`apply.js`](file:///Users/apple/Byten/linkedInScrapper/reach/web/apply.js) | [`api/apply.py`](file:///Users/apple/Byten/linkedInScrapper/reach/api/apply.py), `reach/apply/*` |
| **Activity Tab (Logs, History, Analytics)** | [`partials/activity.html`](file:///Users/apple/Byten/linkedInScrapper/reach/web/partials/activity.html) | [`activity.css`](file:///Users/apple/Byten/linkedInScrapper/reach/web/activity.css) | [`activity.js`](file:///Users/apple/Byten/linkedInScrapper/reach/web/activity.js) | [`api/activity.py`](file:///Users/apple/Byten/linkedInScrapper/reach/api/activity.py), `reach/track/*` |
| **Settings & Dismissed Roles Tab** | [`partials/settings.html`](file:///Users/apple/Byten/linkedInScrapper/reach/web/partials/settings.html) | [`settings.css`](file:///Users/apple/Byten/linkedInScrapper/reach/web/settings.css) | [`settings.js`](file:///Users/apple/Byten/linkedInScrapper/reach/web/settings.js) | [`api/settings.py`](file:///Users/apple/Byten/linkedInScrapper/reach/api/settings.py), [`core/config.py`](file:///Users/apple/Byten/linkedInScrapper/reach/core/config.py) |

---

## Directory Organization

```
linkedInScrapper/
├── AGENTS.md                   # Root Directory & V2 Routing Map
├── PROJECT_STATE.md            # Living project milestones & state ledger
├── CHANGELOG.md                # Release & rebuild history
├── README.md                   # Setup, CLI, and architecture overview
├── run.py                      # Server entrypoint (Uvicorn reach.app:app) & --check
├── cli.py                      # Top-level CLI entrypoint (`reach.cli`)
├── requirements.txt            # Production Python dependencies
├── requirements-dev.txt        # Test dependencies (`pytest`, `httpx`)
├── migrations/                 # Numbered PostgreSQL schema migrations (`0001`..`0004`)
├── docs/                       # Product, Design, Tutorials, ADRs & Redesign plans
├── tests/                      # Unit, golden-logic, offline selector & v2/UI integration tests
└── reach/
    ├── __init__.py
    ├── __main__.py             # `python3 -m reach` CLI runner
    ├── app.py                  # FastAPI root serving `/`, `/assets`, `/sw.js`, `/api/v2/*`
    ├── cli.py                  # Argparse CLI (`crawl`, `apply`, `pipeline`, `login`, `answer-questions`, `maintenance`)
    ├── core/                   # config, db, posts, text, browser, queue (no stage/api imports)
    ├── screening/              # job_seeker, spam, experience, dismissed
    ├── sources/                # store, registry, runners, linkedin_posts, linkedin_jobs, indeed, infopark
    ├── outreach/               # chatgpt, writer, gmail, limits, questions, runners
    ├── apply/                  # form_filler, easy_apply, screening_modal, rate_limit, question_bank*, indeed_apply, runners
    ├── track/                  # activity, analytics, health, timing
    ├── api/                    # 5 `/api/v2` routers: jobs, outreach, apply, activity, settings
    └── web/                    # V2 5-tab vanilla HTML/CSS/JS workspace (`index.html`, `sw.js`, `partials/`)
```
