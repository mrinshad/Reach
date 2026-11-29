# Reach — Product Strategy & Architecture (PRODUCT.md)

This document outlines Reach's product mission, target audience, core capabilities, and brand voice.

---

## 1. Product Mission & Vision

**Reach** is an autonomous, open-source job discovery, screening, and outreach workstation. It bridges the gap between active job discovery and effective communication by automating tedious job searches, filtering out unsuitable roles, preparing customized application drafts via generative AI, and managing LinkedIn Easy Apply applications while maintaining strict safety, human pacing, and user oversight.

---

## 2. Target Audience

1. **Software Engineers & Technical Candidates**: Full-stack, backend, frontend, and systems engineers seeking high-efficiency discovery and outreach across multiple job boards and regional tech hubs.
2. **Proactive Job Seekers**: Candidates who want tailored, high-signal cold outreach to recruiters and engineering managers, avoiding generic mass-blasting.
3. **Power Users & Developers**: Users who value local-first privacy, persistent browser sessions without third-party credential storage, and total visibility over automated browser actions.

---

## 3. Core Feature Pillars

> For an exhaustive, itemized reference of all features and automation capabilities, see the [Features Reference Guide](file:///Users/apple/Byten/linkedInScrapper/docs/FEATURES.md).

### A. Multi-Lane Parallel Queue & Crash-Resilient Recovery
- **Domain Mutexes**: Segregated execution lanes (`linkedin`, `indeed`, `ai_outreach`, `general`) preventing simultaneous sessions on the same platform to protect accounts and avoid `.parentlock` browser conflicts.
- **PC Strain Governor**: Low-RAM protection with execution modes (`sequential` 1x, `balanced` 2x, `turbo` 3x) and native macOS memory headroom guard (`vm_stat`).
- **Quiet Boot & Crash Recovery**: Zero auto-dispatch on server restart. Interrupted and enqueued tasks are staged in memory; an interactive browser dialog prompts the user to either resume or discard.
- **In-Flight Task State Preservation**: Running tasks interrupted mid-run are preserved with all arguments and metadata intact and retried at the head of the queue.
- **Real-Time Queue Cleanup**: Completed tasks are wiped immediately from both memory and `.task_queue_backup.json` upon completion.

### B. LinkedIn Job Portal & Easy Apply Automation
- **Default "Easy Apply (Ready)" Workspace**: Defaults directly to active, unapplied jobs (`DISCOVERED` status), filtering out already dismissed or applied jobs.
- **Automated Form Extraction**: Multi-step application filler detecting text inputs, dropdowns, radio groups, and multi-select checkboxes.
- **Safe Human Pacing**: Configurable delays (Safe 45-75s, Extra Slow 75-120s, Moderate 30-45s) and automatic rate-limit cooldown watchdogs.
- **Rerun Screened Engine**: 1-click batch application rerun for questionnaire jobs once answers are saved in the Question Bank.
- **Bulk Search Importer**: Sequential multi-role crawler enqueuing from CSV or text keywords.

### C. Screening Question & Answer Bank
- **Dedicated Question Bank Workspace**: Centralized repository for all employer questions collected across applications with status and category filters.
- **Instant Inline Editing**: Edit and save answers inline with instant database synchronization.
- **ChatGPT Automated Answering**: Generates candidate-tailored answers using a DB-First protocol to protect curated answers.

### D. Indeed Job Portal & Outreach Workspace
- **Autonomous Indeed Discovery Crawler**: Scrapes job postings with in-stream recruiter email harvesting.
- **1-Click AI Outreach**: Converts discovered Indeed postings directly into candidate pitches in the Review workspace.
- **CAPTCHA & Bot Detection Probes**: Gracefully flags Cloudflare or CAPTCHA checkpoints without account risk.

### E. Dismissal System & Tech Role Protection
- **Dual-Option Dismissal**: "Dismiss Only" vs. "Dismiss & Add to Dismissed Roles" available across all 4 workflows (Discovered, Review, Easy Apply, Indeed Apply).
- **Dedicated Dismissed Roles Registry**: Dedicated PostgreSQL `dismissed_roles` table with search, source filters, and restoration.
- **3-Layer Role Protection**: Regex safeguards preventing core engineering titles from accidental blacklisting.

### F. Generative AI Outreach & Review Workspace
- **Web ChatGPT Custom GPT Integration**: Crafts personalized cold email pitches highlighting candidate tech stack and relevant projects via synthetic clipboard paste.
- **Review Workspace with Docked Drawer**: Natural-scroll candidate view with sticky right-side email editor and `[ ✨ Generate Mail from JD ]` override.
- **Automated Gmail Dispatch**: Pre-attaches resume PDF with 1-click headed review or background silent sending.

### G. Extensible Job Discovery Crawlers
- **Unified Crawler Registry**: Pluggable architecture supporting LinkedIn Hiring Posts, LinkedIn Easy Apply, Indeed Jobs, and Infopark Kochi.
- **Location-Targeted Scrapes**: Full support for geographic keyword targeting (Bengaluru, Kochi, Dubai, Riyadh, etc.).
- **90-Second Inactivity Watchdog**: Safely terminates stalled sessions while preserving discovered records in PostgreSQL.

### H. System Configuration, Session Health & Ergonomics
- **On-Demand Session Health**: Zero false-positive login alerts for ChatGPT and Gmail. Status is maintained on-demand.
- **Status Polling Adjustment**: Configurable update frequency (1s, 3s default, 5s, 10s, 30s) with 30s background tab throttling.
- **Headless Mode Toggle**: 1-click switch between visible window and silent background automation.
- **Responsive Layout**: 100vh locked shell, collapsible 68px/270px sidebar, and mobile drawer navigation.

---

## 4. Voice & Communication Standards

- **Signal Over Noise**: Replace corporate marketing clichés with precise, factual information.
- **Safety-First**: Never compromise user account standing. Always respect platform limits and enforce polite human pacing delays.
- **Transparency**: Every automation step logs terminal output in real time so the user always understands what the system is executing.
