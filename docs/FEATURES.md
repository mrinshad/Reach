# Reach — Feature Catalog & Capabilities Reference (FEATURES.md)

This authoritative document details all functional capabilities, automation engines, resilience mechanisms, and user experience workflows in **Reach**.

---

## Table of Contents

1. [Task Queue, Concurrency & Crash Resilience](#1-task-queue-concurrency--crash-resilience)
2. [LinkedIn Job Portal & Easy Apply Automation](#2-linkedin-job-portal--easy-apply-automation)
3. [Screening Question & Answer Bank](#3-screening-question--answer-bank)
4. [Indeed Job Portal & Outreach Workspace](#4-indeed-job-portal--outreach-workspace)
5. [Dismissal System & Tech Role Safeguards](#5-dismissal-system--tech-role-safeguards)
6. [AI Outreach & Candidate Review Workspace](#6-ai-outreach--candidate-review-workspace)
7. [Job Discovery Crawlers & Inactivity Watchdogs](#7-job-discovery-crawlers--inactivity-watchdogs)
8. [Session Health, System Settings & Ergonomics](#8-session-health-system-settings--ergonomics)

---

## 1. Task Queue, Concurrency & Crash Resilience

### 1.1 Multi-Lane Parallel Processing & Domain Mutexes
- **What It Does**: Segregates background automation tasks into 4 strict domain lanes:
  - `linkedin`: Dedicated exclusively to LinkedIn scraping and Easy Apply workflows.
  - `indeed`: Dedicated exclusively to Indeed crawler and apply workflows.
  - `ai_outreach`: Dedicated to ChatGPT email generation and Gmail compose tasks.
  - `general`: General background maintenance, health checks, and sync tasks.
- **Why It Matters**: Prevents multiple browser workers from accessing the same website simultaneously, avoiding account checkpoint challenges, rate blocks, and Playwright `.parentlock` profile conflicts.
- **Implementation**: [`src/services/automation_tasks.py`](file:///Users/apple/Byten/linkedInScrapper/src/services/automation_tasks.py), [`docs/adr/0002-multi-lane-parallel-processing.md`](file:///Users/apple/Byten/linkedInScrapper/docs/adr/0002-multi-lane-parallel-processing.md).

### 1.2 PC Strain Governor & Hardware Headroom Guard
- **What It Does**: Provides 3 selectable execution modes:
  - **Sequential (1x)**: Strict FIFO execution using minimum system memory.
  - **Balanced (2x)**: Allows two non-competing lanes (e.g. LinkedIn + Indeed) to run simultaneously.
  - **Turbo (3x)**: Maximum parallel throughput across separate domains.
- **macOS Memory Guard**: Automatically queries native macOS memory telemetry via `vm_stat` before dispatching parallel workers. If available memory drops below **1,000 MB**, additional worker launches are deferred until memory pressure normalizes.
- **Implementation**: [`src/services/automation_tasks.py`](file:///Users/apple/Byten/linkedInScrapper/src/services/automation_tasks.py#L386-L408).

### 1.3 Interactive Queue Crash Recovery & Quiet Boot
- **What It Does**: When the application restarts after an interruption, reboot, or crash, it **never** launches browser processes or tasks automatically. Instead, the server boots in a clean, quiet idle state and stages preserved tasks in memory.
- **Confirmation Dialog (`#modalQueueRecovery`)**: When the dashboard opens in a browser, an interactive modal appears listing all preserved tasks with choice actions:
  - **Yes, Continue Tasks**: Resumes the preserved tasks sequentially into the active queue.
  - **Close & Discard**: Permanently wipes the preserved queue from memory and disk; zero browser tasks run.
- **Single-Click Safeguard**: The "Yes, Continue Tasks" button immediately disables and flags itself (`pointer-events: none`) upon the first click to prevent accidental double-execution.
- **Implementation**: [`src/services/automation_tasks.py`](file:///Users/apple/Byten/linkedInScrapper/src/services/automation_tasks.py#L221-L355), [`src/static/js/tasks.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/tasks.js#L680-L760).

### 1.4 In-Flight Task State Preservation
- **What It Does**: Captures active running tasks mid-execution, including raw input parameters, search keywords, cycles, pacing settings, and metadata.
- **Interrupted Recovery Priority**: If an in-flight task is interrupted by an unexpected restart, it is flagged with `interrupted = True` and placed at index `0` (the head of the recovery queue) so it is retried in full rather than skipped.
- **Visual Badge**: Highlighted in the recovery modal with a distinct `⚡ Interrupted (Will Rerun)` badge.
- **Implementation**: [`src/services/automation_tasks.py`](file:///Users/apple/Byten/linkedInScrapper/src/services/automation_tasks.py#L466-L501), [`src/static/js/tasks.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/tasks.js#L696-L715).

### 1.5 Real-Time Queue & Backup File Cleanup
- **What It Does**: When any task finishes executing (whether successful, failed, or cancelled), the worker thread's `finally:` block immediately pops the task from `active_tasks` and calls `_save_queue_backup()`.
- **Why It Matters**: Prevents completed tasks from remaining in the disk backup file (`src/.task_queue_backup.json`), eliminating "ghost" tasks or accidental re-execution across app restarts.
- **Implementation**: [`src/services/automation_tasks.py`](file:///Users/apple/Byten/linkedInScrapper/src/services/automation_tasks.py#L520-L536).

### 1.6 Live Task Drawer & Virtualized Terminal Logs
- **What It Does**: Docked bottom-right drawer tracking real-time queue progress, current step descriptions, lane identifiers, and terminal logs.
- **DOM Virtualization**: Capped to the most recent 200 lines to prevent DOM bloat and browser tab memory leaks during extensive scraping operations.
- **Background Tab Throttling**: Leverages the HTML5 Page Visibility API to throttle polling requests from 3 seconds down to 30 seconds when the dashboard tab is hidden or minimized.
- **Implementation**: [`src/static/js/tasks.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/tasks.js), [`src/static/js/api.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/api.js#L540-L570).

---

## 2. LinkedIn Job Portal & Easy Apply Automation

### 2.1 Dedicated Easy Apply Workspace & Default Filter
- **Default "Easy Apply (Ready)" Selection**: The workspace defaults directly to active, unapplied jobs (`DISCOVERED` status / `pillEasyDiscovered`) rather than "All Jobs". This filters out already dismissed, applied, or closed postings by default so you only see opportunities ready for action.
- **5-KPI Metric Ribbon**: Quick-filter summary cards displaying counts for Total Easy Apply Jobs, Applied, Screening (Questionnaires), Ready in Queue, and Not Found.
- **Implementation**: [`src/static/partials/tab_easy_apply.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_easy_apply.html), [`src/static/js/easy_apply.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/easy_apply.js#L6-L10).

### 2.2 Automated Form Extraction & Submission Engine
- **Multi-Step Modal Navigation**: Automates Next, Review, and Submit button flows in the LinkedIn Easy Apply modal, uploading the active resume PDF.
- **Screening Form Parser**: Detects interactive form inputs including text boxes, numeric fields, single-select dropdowns, radio groups, and multi-select checkboxes.
- **Custom Question Extraction**: When custom questions are encountered, extracts question text and options into PostgreSQL so the user can supply permanent answers in the Question Bank.
- **Implementation**: [`src/services/easy_apply_service.py`](file:///Users/apple/Byten/linkedInScrapper/src/services/easy_apply_service.py).

### 2.3 Safe Human Pacing & Anti-Abuse Watchdog
- **Configurable Submission Delay**:
  - `Safe (45-75s)`: Default human-mimicking delay between applications.
  - `Extra Slow (75-120s)`: Enhanced cooldown for cautious pacing.
  - `Moderate (30-45s)`: Accelerated pacing for high-volume periods.
- **Rate Limit Detection Banner**: If LinkedIn triggers an hourly or daily application throttle notice, Reach pauses automatically and displays a rate-limit safeguard banner with a live countdown timer.
- **Implementation**: [`src/services/easy_apply_service.py`](file:///Users/apple/Byten/linkedInScrapper/src/services/easy_apply_service.py), [`src/static/js/easy_apply.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/easy_apply.js#L1400-L1480).

### 2.4 "Rerun Screened" Batch Automation
- **What It Does**: One-click action button (`Rerun Screened`) that identifies all jobs previously placed in `REQUIRES_QUESTIONNAIRE` status and re-executes them sequentially using newly saved Question Bank answers.
- **Implementation**: [`src/static/js/easy_apply.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/easy_apply.js#L1060-L1110).

### 2.5 Bulk Search & CSV Keyword Importer
- **What It Does**: Allows importing CSV files or multi-line text input containing lists of job titles and target locations. Automatically enqueues sequential search tasks with configurable discovery cycles (e.g. 8–20 passes) and max collected jobs per role.
- **Implementation**: [`src/static/partials/modals.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/modals.html#L800-L920), [`src/static/js/easy_apply.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/easy_apply.js#L1910-L2020).

---

## 3. Screening Question & Answer Bank

### 3.1 Dedicated Question Bank Workspace (`tabQuestionBank`)
- **Centralized Question Repository**: A dedicated management page for all employer screening questions collected across applications.
- **Status & Category Filters**: Filter questions by All, Answered, or Pending (Unanswered), as well as categories (Experience, Education, Sponsorship, General).
- **Inline Editing & Quick Saving**: Click and edit answers inline with immediate database synchronization.
- **Batch Management**: Multi-select questions for batch deletion or category assignment.
- **Implementation**: [`src/static/partials/tab_question_bank.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_question_bank.html), [`src/static/js/question_bank.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/question_bank.js).

### 3.2 AI Automated Answer Generation (DB-First Protocol)
- **What It Does**: Uses ChatGPT with candidate profile context to automatically answer pending screening questions.
- **DB-First Safety**: Checks the existing Question Bank table first to avoid overwriting user-curated custom answers.
- **Implementation**: [`src/services/question_bank_service.py`](file:///Users/apple/Byten/linkedInScrapper/src/services/question_bank_service.py).

---

## 4. Indeed Job Portal & Outreach Workspace

### 4.1 Autonomous Indeed Discovery Crawler
- **What It Does**: Scrapes job listings from `indeed.com` based on keyword and location queries.
- **In-Stream Recruiter Email Harvesting**: Scans employer postings for direct contact emails (`@company.com`) and candidate outreach instructions.
- **Contact Details Extraction**: Identifies hiring contacts, application links, and salary ranges.
- **Implementation**: [`src/services/indeed_apply_service.py`](file:///Users/apple/Byten/linkedInScrapper/src/services/indeed_apply_service.py), [`src/static/js/indeed_apply.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/indeed_apply.js).

### 4.2 One-Click Outreach AI Draft Generation
- **What It Does**: Converts any discovered Indeed job posting with contact details directly into an outreach draft inside the **Review & Drafts** workspace.
- **Implementation**: [`src/static/js/indeed_apply.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/indeed_apply.js#L820-L860).

---

## 5. Dismissal System & Tech Role Safeguards

### 5.1 Dual-Option Dismissal System
- **What It Does**: Available across all 4 primary workspaces (Discovered Jobs, Review & Drafts, LinkedIn Easy Apply, Indeed Apply) for both single items and batch selections:
  - **Dismiss Only**: Removes the specific job posting from view without blacklisting the job title globally.
  - **Dismiss & Add to Dismissed Roles**: Removes the job posting and permanently blacklists the headline in the `dismissed_roles` table so all future crawlers automatically skip it.
- **Preserved Batch State**: Selection state is strictly preserved during modal interactions, ensuring batch operations dispatch the full list of selected IDs.
- **Implementation**: [`src/static/partials/modals.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/modals.html#L310-L350), [`src/static/js/review.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/review.js#L1150-L1270).

### 5.2 Dedicated Dismissed Roles Registry (`tabDismissedRoles`)
- **Centralized Blacklist Management**: Dedicated page listing all blacklisted role titles with source indicators (`LinkedIn`, `Indeed`, `Infopark`, `Manual`), dismissal dates, and reasons.
- **Search & Filter Bar**: Instant search by title or keyword with source filter pills and date sorting.
- **Restoration**: One-click removal of titles from the blacklist to re-enable discovery for previously dismissed roles.
- **Implementation**: [`src/static/partials/tab_dismissed_roles.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_dismissed_roles.html), [`src/static/js/dismissed_roles.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/dismissed_roles.js).

### 5.3 3-Layer Protected Tech Role & Circumstantial Reason Guards
- **Title Protection (`is_protected_tech_role`)**: Hardcoded regex protecting core engineering roles (Full Stack, Backend, Software Engineer, Cloud Engineer, etc.) from being accidentally blacklisted by broad keyword matches.
- **Circumstantial Reason Guard (`is_circumstantial_reason`)**: Circumstantial rejections (e.g. "Location Mismatch", "Requires 10+ Years", "Visa Not Sponsored") reject only the specific posting and are blocked from registering global title blacklists.
- **Implementation**: [`src/db/dismissed_roles.py`](file:///Users/apple/Byten/linkedInScrapper/src/db/dismissed_roles.py).

---

## 6. AI Outreach & Candidate Review Workspace

### 6.1 Custom GPT Cold Outreach Writer
- **What It Does**: Automates Web ChatGPT sessions inside persistent Firefox to generate tailored, high-converting cold email pitches for discovered hiring posts.
- **Tailored Matching**: Highlights candidate skills, tech stack overlap, relevant projects, and attaches the active resume.
- **Anti-Hallucination & Override**: Enforces strict instructions ensuring accurate experience numbers and truthful qualifications.
- **Synthetic Paste Dispatch**: Uses native clipboard/paste injection to prevent premature message sending during ChatGPT generation.
- **Implementation**: [`src/services/chatgpt_service.py`](file:///Users/apple/Byten/linkedInScrapper/src/services/chatgpt_service.py).

### 6.2 Review & Drafts Workspace with Docked Side Drawer
- **Full-Width Outreach Table**: Displays all generated and pending email drafts with quick status filter pills (`Generated`, `Pending`, `All`).
- **Sticky Docked Right-Side Drawer**: Side-by-side view allowing candidate review and editing of the email body, subject line, and recipient address with independent scrolling.
- **`[ ✨ Generate Mail from JD ]` Button**: On-demand re-generation override allowing instant pitch generation directly from the review drawer.
- **Implementation**: [`src/static/partials/tab_review.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/tab_review.html), [`src/static/js/review.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/review.js).

### 6.3 Automated Gmail Dispatch
- **Direct Dispatch**: 1-click silent background email sending via persistent Firefox Playwright context.
- **Open in Gmail**: Launches a visible Firefox window with the recipient, subject line, body text, and resume PDF pre-filled in compose for manual review.
- **Implementation**: [`src/services/gmail_service.py`](file:///Users/apple/Byten/linkedInScrapper/src/services/gmail_service.py), [`src/static/js/review.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/review.js#L540-L600).

---

## 7. Job Discovery Crawlers & Inactivity Watchdogs

### 7.1 Pluggable Crawler Registry (`SCRAPER_REGISTRY`)
- **Multi-Platform Support**: Pluggable scraping engine supporting:
  - **LinkedIn Hiring Posts**: Playwright crawler scanning live recruiter feeds.
  - **LinkedIn Job Portal (Easy Apply)**: Direct job search and Easy Apply card collector.
  - **Indeed Jobs**: Indeed listings with contact email discovery.
  - **Infopark Kochi Companies**: Portal crawler extracting tech park openings.
- **Implementation**: [`src/services/automation_tasks.py`](file:///Users/apple/Byten/linkedInScrapper/src/services/automation_tasks.py#L40-L105), [`scripts/`](file:///Users/apple/Byten/linkedInScrapper/scripts/).

### 7.2 Inactivity Watchdogs & Safe Teardown
- **90-Second Watchdog**: Automatically monitors active crawler runs. If browser navigation stalls or network drops for 90 seconds, the context terminates safely and discovered posts are preserved in PostgreSQL.
- **Implementation**: [`src/services/automation_tasks.py`](file:///Users/apple/Byten/linkedInScrapper/src/services/automation_tasks.py).

---

## 8. Session Health, System Settings & Ergonomics

### 8.1 On-Demand Session Health Probes
- **Zero False-Positive Alerts**: Eliminated proactive SQLite cookie polling for ChatGPT and Gmail that triggered false "Not Logged In" warnings. Health status is maintained on-demand, and alerts are only shown if a running task hits a logged-out screen.
- **Firefox Cookie Probes**: Lightweight session cookie verification for LinkedIn and Indeed.
- **Implementation**: [`src/services/health_service.py`](file:///Users/apple/Byten/linkedInScrapper/src/services/health_service.py), [`src/static/js/api.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/api.js#L10-L75).

### 8.2 Real-Time Status Polling Adjustment
- **Configurable Polling Interval**: Selectable in System Settings (`1s`, `3s default`, `5s`, `10s`, `30s`) to customize update frequency and minimize resource consumption.
- **Persistent Storage**: Saved to PostgreSQL `settings` and `config.json`.
- **Implementation**: [`src/config.py`](file:///Users/apple/Byten/linkedInScrapper/src/config.py), [`src/static/partials/modals.html`](file:///Users/apple/Byten/linkedInScrapper/src/static/partials/modals.html#L70-L85).

### 8.3 Headless / Headed Automation Switch
- **1-Click Quick Toggle**: Instant toggle between visible window automation (Headed) and silent background automation (Headless) from the sidebar footer or Settings modal.
- **Implementation**: [`src/api/settings.py`](file:///Users/apple/Byten/linkedInScrapper/src/api/settings.py), [`src/static/js/modals.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/modals.js#L60-L100).

### 8.4 Multi-Channel Notifications & Audio Chimes
- **Audio Chimes**: Web Audio API completion and error chimes.
- **In-App Notification Center**: Topbar bell dropdown with timestamped automation logs and undo links.
- **Native OS Push Notifications**: Web Push Service Worker alerts (`sw.js`).
- **Implementation**: [`src/static/js/notifications.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/js/notifications.js), [`src/static/sw.js`](file:///Users/apple/Byten/linkedInScrapper/src/static/sw.js).

### 8.5 Responsive Ergonomic Layout
- **100vh Locked Shell**: Prevents entire-window double scrollbars.
- **Collapsible Sidebar**: Smooth toggle between 68px icon-only rail and 270px full view with fluid canvas synchronization.
- **Mobile Drawer Navigation**: Slide-out mobile sidebar overlay for tablet and mobile viewports.
- **Implementation**: [`src/static/css/layout.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/layout.css), [`src/static/css/sidebar.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/sidebar.css), [`src/static/css/responsive.css`](file:///Users/apple/Byten/linkedInScrapper/src/static/css/responsive.css).
