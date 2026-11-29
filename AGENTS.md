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
- **Codebase Knowledge Graph**: graphify-out/GRAPH_REPORT.md

## 2. Core Agent Rules
All agents operating in this workspace must respect the rules in `.agents/rules/`:
1. **UI & UX Craft** (`.agents/rules/ui-craft.md`): Reject generic "AI slop", unprompted gradients, low contrast, and unverified mockups.
2. **Code Discipline** (`.agents/rules/code-discipline.md`): Enforce the Ponytail 7-step Necessity Ladder. Rely on standard library and native features before adding packages.
3. **Change Tracking** (`.agents/rules/change-tracking.md`): Log modifications in CHANGELOG.md, keep PROJECT_STATE.md updated, and record ADRs for structural changes.
4. **Knowledge Graph** (`.agents/rules/graphify.md`): Query `graphify-out/` before answering complex codebase architecture questions.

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
> - **DO NOT** edit `src/static/index.html` directly. Edit the designated partial in `src/static/partials/`. The backend dynamically assembles and synchronizes `index.html`.
> - **DO NOT** read all of `src/static/style.css` (4,800+ lines). Check the **Routing Matrix** below and edit **ONLY** the designated file in `src/static/css/`.
> - **DO NOT** commit changes to git unless the user explicitly commands it.
> - **NO APPLY LINK BUTTON**: The user explicitly rolled back the apply link button. Do not add or restore apply link buttons.

---

## Hierarchical AGENTS.md Navigation Network

Every subsystem within Reach features a dedicated `AGENTS.md` guide containing localized maps, schemas, function references, and rules:

1. [**Root System Directory**](file:///Users/apple/Byten/linkedInScrapper/AGENTS.md) (This file)
2. [**Backend Subsystems (`src/AGENTS.md`)**](file:///Users/apple/Byten/linkedInScrapper/src/AGENTS.md)
3. [**FastAPI REST Routers (`src/api/AGENTS.md`)**](file:///Users/apple/Byten/linkedInScrapper/src/api/AGENTS.md)
4. [**Database Queries & Models (`src/db/AGENTS.md`)**](file:///Users/apple/Byten/linkedInScrapper/src/db/AGENTS.md)
5. [**Playwright Workers & Automation (`src/services/AGENTS.md`)**](file:///Users/apple/Byten/linkedInScrapper/src/services/AGENTS.md)
6. [**Frontend UI Architecture (`src/static/AGENTS.md`)**](file:///Users/apple/Byten/linkedInScrapper/src/static/AGENTS.md)
7. [**Client JavaScript Modules (`src/static/js/AGENTS.md`)**](file:///Users/apple/Byten/linkedInScrapper/src/static/js/AGENTS.md)
8. [**Modular CSS Design Tokens & Styles (`src/static/css/AGENTS.md`)**](file:///Users/apple/Byten/linkedInScrapper/src/static/css/AGENTS.md)
9. [**HTML Component Partials (`src/static/partials/AGENTS.md`)**](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/AGENTS.md)
10. [**CLI Scrapers & Standalone Tools (`scripts/AGENTS.md`)**](file:///Users/apple/Byten/linkedInScrapper/scripts/AGENTS.md)
11. [**System Documentation & Workflows (`docs/AGENTS.md`)**](file:///Users/apple/Byten/linkedInScrapper/docs/AGENTS.md)

---

## Component-to-File Routing Matrix

When tasked with modifying a feature, UI element, workflow, or API, use this table to navigate directly to the responsible files:

| Feature / UI Component | HTML Partial (`src/static/partials/`) | Modular CSS (`src/static/css/`) | Client JS (`src/static/js/`) | Backend / API (`src/`) |
|---|---|---|---|---|
| **Left Sidebar & Navigation** | [`sidebar.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/sidebar.html) | [`sidebar.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/sidebar.css) | [`sidebar.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/sidebar.js) (`switchTab`, `toggleSidebarCollapse`) | `src/api/stats.py` (`/api/stats`) |
| **Crawler Trigger & Source Select** | [`sidebar.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/sidebar.html) | [`sidebar.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/sidebar.css) | [`crawler.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/crawler.js) (`triggerSelectedCrawl`, `fetchScrapers`) | `src/api/tasks.py` (`/api/scrape`), `src/services/automation_tasks.py` |
| **Topbar & Health Status** | [`topbar.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/topbar.html) | [`layout.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/layout.css) | [`api.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/api.js) (`fetchHealth`, `updateHealthPill`) | `src/api/stats.py` (`/api/health`), `src/services/health_service.py` |
| **Notification Center & Chimes** | [`topbar.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/topbar.html) | [`layout.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/layout.css) | [`notifications.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/notifications.js) (`sendAppNotification`, `playNotificationSound`) | Root `/sw.js` via `src/app.py` |
| **Dashboard Overview (Home)** | [`tab_analytics.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_analytics.html) | [`dashboard.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/dashboard.css) | [`analytics.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/analytics.js) (`loadAnalytics`, `renderDailyAppliedChart`) | `src/api/stats.py` (`/api/analytics`), `src/db/analytics.py` |
| **Headless Browser Mode Switch** | [`tab_analytics.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_analytics.html) | [`dashboard.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/dashboard.css) | [`modals.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/modals.js) (`toggleQuickHeadless`, `updateHeadlessUI`) | `src/api/settings.py` (`POST /api/settings/headless`), `src/config.py` |
| **Discovered Jobs Tab** | [`tab_discovered.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_discovered.html) | [`discovered.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/discovered.css) | [`discovered.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/discovered.js) (`fetchDiscoveredPosts`, `renderPostsTable`) | `src/api/posts.py` (`GET /api/posts`), `src/db/posts.py` |
| **2-Tier Search & Experience Toolbar** | [`tab_discovered.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_discovered.html) | [`discovered.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/discovered.css) | [`discovered.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/discovered.js) (`applyFilters`, `setExpFilter`) | `src/api/posts.py` (`/api/locations`, `/api/reasons`) |
| **Review & Drafts Workspace** | [`tab_review.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_review.html) | [`review.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/review.css) | [`review.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/review.js) (`fetchReviewPosts`, `saveActiveDraftEdits`) | `src/api/posts.py`, `src/api/tasks.py` (`/api/generate-email/{id}`) |
| **Generate Mail from JD Button** | [`tab_review.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_review.html) | [`review.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/review.css) | [`review.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/review.js) (`generateEmailForActiveDraft`) | `src/api/tasks.py` (`POST /api/generate-email/{id}?force=true`) |
| **Direct Gmail Dispatch** | [`tab_review.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_review.html) | [`review.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/review.css) | [`review.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/review.js) (`sendActiveDraftDirectly`, `openActivePostInGmail`) | `src/api/tasks.py` (`/api/send-direct/{id}`, `/api/open-gmail/{id}`) |
| **LinkedIn Easy Apply Workspace** | [`tab_easy_apply.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_easy_apply.html) | [`easy_apply.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/easy_apply.css) | [`easy_apply.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/easy_apply.js) (`fetchEasyApplyPosts`, `setEasyPostStatus`, `batchSetEasyStatus`, `openBulkSearchModal`, `submitBulkEasySearch`, `NOT_FOUND` handling) | `src/api/posts.py` (`POST /api/posts/{id}/status`, `POST /api/posts/status-batch`), `src/api/tasks.py` (`POST /api/scrape/easy-apply`, `POST /api/scrape/easy-apply/batch`, `POST /api/easy-apply/{id}`), `src/services/easy_apply_service.py` |
| **Indeed Job Portal & Apply** | [`tab_indeed_apply.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_indeed_apply.html) | [`indeed_apply.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/indeed_apply.css) | [`indeed_apply.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/indeed_apply.js) (`fetchIndeedApplyPosts`, `batchApplySelectedIndeedJobs`, `triggerIndeedApplyCrawl`) | `src/api/tasks.py` (`POST /api/scrape/indeed-apply`, `POST /api/indeed-apply/{id}`, `POST /api/indeed-apply/batch`), `src/services/indeed_apply_service.py` |
| **Screening Questionnaire Modal** | [`tab_easy_apply.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_easy_apply.html) (`#modalScreeningQuestions`) | [`easy_apply.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/easy_apply.css) | [`easy_apply.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/easy_apply.js) (`openScreeningModal`, `parseScreeningQuestions`, `triggerScreeningRescan`, `markScreeningAsReady`, `findQuestionBankAnswer`) | `src/services/easy_apply_service.py` (`REQUIRES_QUESTIONNAIRE` questionnaire parsing & extraction) |
| **Screening Question & Answer Bank (Dedicated Page)** | [`tab_question_bank.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_question_bank.html) | [`question_bank.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/question_bank.css) | [`question_bank.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/question_bank.js) (`loadQuestionBankPage`, `deleteSingleQuestion`, `triggerBatchDeleteQuestions`, `saveSingleQuestionAnswer`, `saveAllQuestionBankPageAnswers`, `submitAddQuestion`) | `src/services/question_bank_service.py`, `src/db/question_bank.py`, `src/api/tasks.py` (`/api/easy-apply/questions`, `DELETE /api/easy-apply/questions/{key}`, `POST /api/easy-apply/questions/delete-batch`, `POST /api/easy-apply/questions/create`, `POST /api/easy-apply/questions/answers`) |
| **Dismissed Roles Registry (Dedicated Page)** | [`tab_dismissed_roles.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_dismissed_roles.html) | [`dismissed_roles.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/dismissed_roles.css) | [`dismissed_roles.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/dismissed_roles.js) (`loadDismissedRolesPage`, `handleSearchDismissedRoles`, `handleSourceFilterDismissedRoles`, `handleSortDismissedRoles`, `deleteSingleDismissedRole`, `deleteBatchDismissedRoles`, `submitAddDismissedRole`, `syncDismissedRolesFromHistory`) | `src/db/dismissed_roles.py`, `src/api/dismissed_roles.py` (`GET /api/dismissed-roles`, `POST /api/dismissed-roles`, `DELETE /api/dismissed-roles/{id}`, `POST /api/dismissed-roles/delete-batch`, `POST /api/dismissed-roles/sync`) |
| **Safe Pacing & Rate Limit Safeguard** | [`tab_easy_apply.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_easy_apply.html) (`#easyRateLimitBanner`) | [`easy_apply.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/easy_apply.css) | [`easy_apply.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/easy_apply.js) (`checkRateLimitSafeguard`, `resumeEasyApplySafeguard`) | `src/services/easy_apply_service.py` (`check_linkedin_rate_limit`), `src/api/tasks.py` (`/api/easy-apply/rate-limit-status`, `/api/easy-apply/rate-limit-resume`) |
| **Sent & Cancelled History (Others)** | [`tab_sent.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_sent.html) | [`history.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/history.css) | [`history.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/history.js) (`fetchSentPosts`, `revertPostToDraft`, `switchHistoryView`) | `src/api/posts.py` (`status=OTHERS`, `revert`) |
| **Activity Run Logs & In-Place Retry** | [`tab_sent.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_sent.html), [`modals.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/modals.html) (`#modalRunTerminalLogs`) | [`history.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/history.css) | [`history.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/history.js) (`fetchActivityLogs`, `renderActivityLogs`, `openRunLogsModal`, `deleteRunLogItem`, `retryActivityRun`) | `src/api/tasks.py` (`GET /api/activity-logs`, `DELETE /api/activity-logs/{id}`, `POST /api/activity-logs/{id}/retry`), `src/db/activity_logs.py`, `src/services/automation_tasks.py` |
| **Task Drawer & Live Logs** | [`task_drawer.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/task_drawer.html) | [`tasks.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/tasks.css) | [`tasks.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/tasks.js) (`pollTaskStatus`, `changeConcurrencyMode`, `cancelSpecificActiveTask`, `cancelQueuedTask`) | `src/api/tasks.py` (`/api/tasks/status`, `/api/tasks/concurrency`, `/api/tasks/active/*`, `/api/tasks/queue/*`) |
| **Dialog Modals (All 8 Dialogs)** | [`modals.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/modals.html) | [`modals.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/modals.css) | [`modals.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/modals.js) (`openPostModal`, `submitManualJd`) | `src/api/posts.py`, `src/api/settings.py` |
| **Mobile Sidebar & Drawer** | [`index_layout.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/index_layout.html) | [`responsive.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/responsive.css) | [`sidebar.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/sidebar.js) (`closeMobileSidebar`) | N/A |

---

## Directory Organization

```
linkedInScrapper/
├── AGENTS.md                                # Root Directory & Routing Map (This file)
├── run.py                                   # Server entrypoint (Uvicorn / FastAPI)
├── requirements.txt                         # Python dependencies
├── scripts/
│   ├── AGENTS.md                            # CLI & Scraper Standalone Guide
│   ├── linkedin_posts_search.py             # Playwright LinkedIn hiring post crawler
│   ├── linkedin_job_search.py               # LinkedIn Easy Apply discovery crawler
│   ├── backfill_screening_questions.py      # Screening questions log recovery script
│   ├── infopark_jobs_search.py              # Infopark Kochi companies-job crawler
│   └── ...                                  # Batch testing & session diagnostic probes
├── docs/
│   ├── AGENTS.md                            # Architecture & Workflows Documentation Guide
│   ├── file_architecture.md                 # Complete system file architecture & directory tree
│   ├── workflows.md                         # End-to-end user workflows & lifecycle diagrams
│   └── implementation_plan.md               # Safety guidelines & completed milestone roadmap
└── src/
    ├── AGENTS.md                            # Backend & Automation Agent Guide
    ├── app.py                               # FastAPI root application & template compiler
    ├── config.py                            # Settings configuration loader & serializer
    ├── api/
    │   ├── AGENTS.md                        # REST API Routers Guide
    │   ├── __init__.py                      # Aggregates modular routers into api_router
    │   ├── models.py                        # Pydantic request models & constants
    │   ├── posts.py                         # Post querying, filtering, manual ingestion & status
    │   ├── tasks.py                         # FIFO queue, scrapers, Easy Apply & activity logs
    │   ├── stats.py                         # Dashboard counters, analytics & session health
    │   └── settings.py                      # Configuration, resume uploads & Headless toggle
    ├── services/
    │   ├── AGENTS.md                        # Automation & Browser Services Guide
    │   ├── __init__.py                      # Services package re-exports
    │   ├── automation_tasks.py              # Sequential FIFO TaskManager & watchdog runners
    │   ├── easy_apply_service.py            # LinkedIn Easy Apply crawler & modal questionnaire automation
    │   ├── question_bank_service.py         # Screening question aggregation, deduplication & answers
    │   ├── chatgpt_service.py               # Web ChatGPT Custom GPT orchestrator
    │   ├── gmail_service.py                 # Gmail compose automation & direct dispatch
    │   ├── firefox_connector.py             # Persistent Playwright Firefox context lifecycle
    │   ├── chrome_connector.py              # Fallback Chrome CDP browser connector
    │   ├── health_service.py                # Database & browser session cookie health probes
    │   └── experience_extractor.py          # Regex years of experience & fresher parser
    ├── db/
    │   ├── AGENTS.md                        # Database Queries & Schema Guide
    │   ├── __init__.py                      # Database package re-exports
    │   ├── connection.py                    # Connection pooling & table migrations
    │   ├── posts.py                         # Post upsert, filtering, pagination & status updates
    │   ├── settings.py                      # Persistent settings key-value store
    │   ├── analytics.py                     # Aggregated conversion analytics & trend queries
    │   └── activity_logs.py                 # Automated background task & crawl run history
    └── static/
        ├── AGENTS.md                        # Frontend Component & Static Asset Guide
        ├── index_layout.html                # Master HTML layout template with include markers
        ├── index.html                       # Auto-synchronized single-page HTML
        ├── app.js                           # Master client bootstrapper
        ├── style.css                        # Master stylesheet importing css/ modules
        ├── sw.js                            # Service Worker for push notifications
        ├── js/
        │   ├── AGENTS.md                    # Client JavaScript Modules Guide
        │   ├── state.js                     # Global dashboard state & configuration
        │   ├── utils.js                     # Dialogs, snackbar toasts & formatters
        │   ├── notifications.js             # Web Push, audio chimes & notification center
        │   ├── sidebar.js                   # Tab switching & sidebar collapse
        │   ├── api.js                       # API communications & stats polling
        │   ├── discovered.js                # Discovered jobs table & 2-tier filters
        │   ├── review.js                    # Review queue, AI editor & Gmail dispatch
        │   ├── history.js                   # Sent & cancelled history table
        │   ├── crawler.js                   # Scraper triggers & platform selection
        │   ├── tasks.js                     # Live task drawer & log streaming
        │   ├── modals.js                    # Dialog overlays & Headless switch
        │   └── analytics.js                 # Chart.js visualizations
        ├── css/
        │   ├── AGENTS.md                    # CSS Selectors & Tokens Guide
        │   ├── variables.css                # Design tokens & color palette
        │   ├── base.css                     # Resets, buttons, badges & skeleton
        │   ├── layout.css                   # App shell, topbar & notification center
        │   ├── sidebar.css                  # Navigation sidebar & crawler card
        │   ├── dashboard.css                # KPI metric cards & headless toggle
        │   ├── discovered.css               # Discovered jobs table & search toolbar
        │   ├── review.css                   # Candidate review card & natural scroll
        │   ├── history.css                  # Sent & cancelled tables & chips
        │   ├── tasks.css                    # Task queue drawer & terminal logs
        │   ├── modals.css                   # Dialog modals & snackbar alerts
        │   └── responsive.css               # Media queries for mobile & tablet
        └── partials/
            ├── AGENTS.md                    # HTML Partials & DOM Elements Guide
            ├── sidebar.html                 # Navigation sidebar partial
            ├── topbar.html                  # Top header bar partial
            ├── task_drawer.html             # Task queue & log drawer partial
            ├── tab_analytics.html           # Analytics overview tab partial
            ├── tab_discovered.html          # Discovered jobs table tab partial
            ├── tab_review.html              # Review & drafts workspace partial
            ├── tab_sent.html                # Outreach history tab partial
            └── modals.html                  # Modal dialogs partial
```
