# 🚀 Reach — Complete User Guide & Interactive Tutorial (TUTORIAL.md)

Welcome to **Reach**! This comprehensive tutorial walks you through every feature of the platform, from initial setup to running multi-lane job scrapers, automating LinkedIn Easy Apply with custom screening questions, crafting AI-tailored cold emails, and managing your background automation safely.

---

## Table of Contents

1. [System Architecture & Mental Model](#1-system-architecture--mental-model)
2. [5-Minute Quickstart & First-Time Setup](#2-5-minute-quickstart--first-time-setup)
3. [Dashboard Layout & Navigation Tour](#3-dashboard-layout--navigation-tour)
4. [Step-by-Step User Journeys](#4-step-by-step-user-journeys)
   - [Journey 1: Autonomous Job Discovery Crawlers](#journey-1-autonomous-job-discovery-crawlers)
   - [Journey 2: LinkedIn Easy Apply & Automated Submissions](#journey-2-linkedin-easy-apply--automated-submissions)
   - [Journey 3: Screening Questionnaires & Question Bank](#journey-3-screening-questionnaires--question-bank)
   - [Journey 4: Indeed Job Portal & Recruiter Email Discovery](#journey-4-indeed-job-portal--recruiter-email-discovery)
   - [Journey 5: AI Cold Outreach & Gmail Dispatch](#journey-5-ai-cold-outreach--gmail-dispatch)
   - [Journey 6: Dual-Option Dismissal & Blacklist Management](#journey-6-dual-option-dismissal--blacklist-management)
   - [Journey 7: Queue Monitoring, Crash Recovery & Memory Tuning](#journey-7-queue-monitoring-crash-recovery--memory-tuning)
5. [Pro Tips, Safety Guidelines & FAQ](#5-pro-tips-safety-guidelines--faq)

---

## 1. System Architecture & Mental Model

Reach is designed as a **local-first automation workstation**. Unlike web extensions or hosted SaaS tools, Reach runs directly on your computer:

```
┌────────────────────────────────────────────────────────────────────────┐
│                          Reach UI (Browser Dashboard)                  │
│                     http://localhost:8000 (Vanilla JS)                 │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ REST API
┌───────────────────────────────────▼────────────────────────────────────┐
│                       FastAPI Backend Server                           │
│               TaskManager (Multi-Lane Queue & Strain Governor)         │
└──────────────┬────────────────────────────┬────────────────────────────┘
               │ Database Queries           │ Browser Automation
┌──────────────▼─────────────┐ ┌────────────▼────────────────────────────┐
│      PostgreSQL (5432)     │ │        Playwright Persistent Firefox    │
│  - posts                   │ │  - LinkedIn profile                     │
│  - activity_logs           │ │  - Indeed profile                       │
│  - question_bank           │ │  - ChatGPT custom GPT session           │
│  - dismissed_roles         │ │  - Gmail session                        │
└────────────────────────────┘ └─────────────────────────────────────────┘
```

### Key Pillars:
1. **Zero Credential Storage**: Reach never asks for or stores your passwords. Instead, you log in once directly in a persistent Firefox browser profile (`~/.playwright_firefox_profile`).
2. **Multi-Lane Concurrency**: Operations on LinkedIn, Indeed, and ChatGPT are separated into independent domain lanes so they never collide or trigger account checkpoints.
3. **Total User Oversight**: Every automation step logs terminal output in real time so you can inspect what the browser is doing.

---

## 2. 5-Minute Quickstart & First-Time Setup

### Step 1: Install Dependencies & PostgreSQL
Make sure PostgreSQL is running locally on port 5432 and Python 3.10+ is installed:

```bash
# Clone the repository
git clone https://github.com/mrinshad/Reach.git
cd Reach

# Install Python requirements
pip install -r requirements.txt

# Install Playwright Firefox browser binary
playwright install firefox
```

### Step 2: One-Time Manual Login (Persistent Firefox)
Reach uses an isolated Firefox profile located at `~/.playwright_firefox_profile`. Because credentials are not stored in code, you log in manually once:

1. Launch headed Firefox using the test diagnostic probe:
   ```bash
   python scripts/test_firefox_chatgpt.py
   ```
2. In the opened browser window:
   - Log into **LinkedIn** (`linkedin.com`).
   - Log into **ChatGPT** (`chatgpt.com`).
   - Log into **Gmail** (`mail.google.com`).
3. Close the browser window. Your login sessions, cookies, and local storage remain securely saved on your machine.

### Step 3: Configure Your Resume & Settings
1. Place your resume PDF in the `resumes/` folder (e.g. `resumes/my_resume.pdf`).
2. Copy `config.example.json` to `config.json` (or configure it directly in the UI later).
3. Start the application:
   ```bash
   python run.py
   ```
4. Open your browser and navigate to: **[http://localhost:8000](http://localhost:8000)**.

---

## 3. Dashboard Layout & Navigation Tour

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│  Reach [=]             Dashboard Overview                [+ Add JD] [🔔 3]       │
├───────────────┬──────────────────────────────────────────────────────────────────┤
│ 📊 Dashboard  │                                                                  │
│ 🌐 Crawlers   │  [ KPI Card 1 ] [ KPI Card 2 ] [ KPI Card 3 ] [ KPI Card 4 ]     │
│ 🔍 Discovered │                                                                  │
│ 💼 Easy Apply │  ┌────────────────────────────────────────────────────────────┐  │
│ 🔵 Indeed     │  │ Filter Pills: [ All ] [ Ready ] [ Screening ] [ Applied ]  │  │
│ 📋 Questions  │  ├────────────────────────────────────────────────────────────┤  │
│ ✍️ Review     │  │ Data Table / Candidate Cards                               │  │
│ 🕒 History    │  │                                                            │  │
│ 🚫 Dismissed  │  └────────────────────────────────────────────────────────────┘  │
├───────────────┤                                                                  │
│ 📄 Resume.pdf │                                              ┌────────────────┐  │
│ 👁️ Headed     │                                              │ Task Drawer ⚡ │  │
│ ⚙️ Settings   │                                              │ Live Logs...   │  │
│ 🔄 Sync       │                                              └────────────────┘  │
└───────────────┴──────────────────────────────────────────────────────────────────┘
```

### 1. Left Sidebar Navigation
- **Dashboard**: High-level conversion metrics, outreach breakdown charts, and quick-launch widgets.
- **Job Crawlers**: Centralized portal selector to configure and trigger scrapers across LinkedIn, Indeed, and Infopark.
- **Discovered Jobs**: Feed of incoming raw hiring posts extracted from LinkedIn feeds and company portals.
- **Easy Apply**: Dedicated workspace for LinkedIn job search, Easy Apply form filling, and pacing management.
- **Indeed Apply**: Portal for scraping Indeed job listings and harvesting recruiter contact emails.
- **Question Bank**: Dedicated screening question repository to manage and automate questionnaire answers.
- **Review & Drafts**: Side-by-side workspace to inspect job posts and edit AI-crafted cold emails before sending.
- **Sent & History**: Unified history table of all sent emails, cancelled applications, and background run logs.
- **Dismissed Roles**: Blacklist registry of titles automatically filtered out by discovery crawlers.

### 2. Sidebar Footer Utilities
- **Active Resume Pill**: Shows the active resume PDF. Click the upload icon to replace it anytime.
- **Headed / Headless Switch**: 1-click toggle between visible automation (`Headed`) and silent background running (`Headless`).
- **Settings Modal (`⚙️`)**: Configure polling frequency, search keywords, ChatGPT URL, and pacing intervals.
- **Sync Button (`🔄`)**: Instantly refreshes metrics and table data from PostgreSQL.

### 3. Topbar Actions
- **`+ Add JD`**: Manually paste a job description from any source to immediately generate an AI outreach pitch.
- **`Direct Outreach`**: Compose and send a proactive cold pitch directly to a recruiter without an existing posting.
- **Notification Center (`🔔`)**: Activity bell with timestamped event logs, audio chimes, and instant Undo links.

---

## 4. Step-by-Step User Journeys

---

### Journey 1: Autonomous Job Discovery Crawlers

*Use this journey when you want to scan LinkedIn hiring posts or local tech park portals for developer openings.*

1. In the sidebar, click **Job Crawlers** (or stay on the Dashboard).
2. Select your **Scraping Source**:
   - `LinkedIn Hiring Posts`: Scans posts written by recruiters and hiring managers.
   - `Infopark Kochi Companies`: Scans Kerala IT park company career portals.
3. Choose your **Target Location / Hub** (e.g., `Dubai`, `Riyadh`, `Bengaluru`, `Kochi`, or leave blank for anywhere).
4. Enter target **Keywords** (e.g., `Full Stack Developer`, `Backend Engineer`, `React`).
5. Set **Cycles** (e.g. 10 passes; each cycle scrolls and extracts ~10–25 jobs).
6. Click **`⚡ Launch Crawler`**:
   - A new task appears in the **Task Drawer** at the bottom-right.
   - You can watch the real-time terminal stream as posts are parsed, evaluated for tech stack relevance, and saved.
7. Click **Discovered Jobs** in the sidebar to review all collected openings.

---

### Journey 2: LinkedIn Easy Apply & Automated Submissions

*Use this journey to discover LinkedIn job listings with Easy Apply enabled and apply to them with human-like pacing.*

1. In the sidebar, click **Easy Apply** (`tabEasyApply`).
2. **Default Workspace View**: The page defaults to the **"Easy Apply (Ready)"** tab (`pillEasyDiscovered`).
   - Already dismissed, applied, and closed jobs are filtered out by default so your list stays clean and focused.
3. **Collect New Jobs**:
   - In the top crawler bar, enter your keywords (e.g. `Full Stack Developer`) and location (e.g. `India` or `Dubai`).
   - Choose your submission delay:
     - `🛡️ Safe (45-75s)`: Recommended human pacing.
     - `🐢 Extra Slow (75-120s)`: Best for newer accounts.
     - `⚡ Moderate (30-45s)`: Faster submission.
   - Set **Cycles** (e.g. `8`) and **Max Jobs** (e.g. `50`).
   - Click **`Collect Jobs`**. The crawler discovers matching Easy Apply postings and saves them into your queue.
4. **Applying to Jobs**:
   - **Single Apply**: Click the blue `⚡ Apply Now` button on any row.
   - **Batch Apply**: Check the boxes next to multiple jobs, or check the header box to select all visible jobs.
   - In the floating batch banner, click **`⚡ Apply to Selected Jobs`**.
5. **Rate-Limit Safeguards**:
   - If LinkedIn displays a pacing limit or security notice, Reach pauses automatically and shows the **Rate Limit Safeguard Banner** with a countdown timer. When the cooldown ends, you can resume safely.

---

### Journey 3: Screening Questionnaires & Question Bank

*Use this journey when an employer's Easy Apply modal requires custom questionnaire answers.*

```
Employer Post ──> Easy Apply ──> Custom Questionnaire Detected
                                              │
                      ┌───────────────────────┴───────────────────────┐
                      ▼                                               ▼
            Answer Exists in Bank                           Answer Missing
                      │                                               │
             Auto-fills & Submits                          Flagged: REQUIRES_QUESTIONNAIRE
                                                                      │
                                                           User answers in Question Bank
                                                                      │
                                                           Click [ ⚡ Rerun Screened ]
```

1. **How Questionnaires are Detected**:
   - When the Easy Apply runner hits a custom question (e.g. *"How many years of React experience do you have?"* or *"Do you require visa sponsorship?"*), it checks the Question Bank.
   - If an answer exists, it auto-fills and submits.
   - If an answer is missing, it marks the job as **`Requires Questionnaire`** and extracts the question into the Question Bank.
2. **Answering Questions in the Question Bank**:
   - In the sidebar, click **Question Bank** (`tabQuestionBank`).
   - Click the **Pending (Unanswered)** tab to see questions awaiting your answer.
   - **Manual Inline Answer**: Click the answer field, type your answer (e.g. `5` or `Yes`), and click **Save**.
   - **AI Auto-Answer**: Click **`Answer with AI`**. Reach uses ChatGPT with your resume background to draft answers following a strict DB-First protocol (existing answers are never overwritten).
3. **Submitting All Screened Jobs**:
   - Navigate back to **Easy Apply**.
   - Click the **`⚡ Rerun Screened`** button in the filter bar.
   - Reach re-queues all jobs that were waiting for questionnaires and submits them using your newly saved answers!

---

### Journey 4: Indeed Job Portal & Recruiter Email Discovery

*Use this journey to scrape Indeed listings and find direct recruiter emails for high-signal outreach.*

1. In the sidebar, click **Indeed Apply** (`tabIndeedApply`).
2. Enter your job keywords and location.
3. Click **`⚡ Collect Indeed Jobs`**.
4. The crawler extracts job listings, company names, and in-stream recruiter contact emails (`recruiter@company.com`).
5. **1-Click AI Outreach**:
   - On any job row with a contact email, click the **`✨ Draft Pitch`** button.
   - The job description is transferred directly to the **Review & Drafts** workspace for cold email generation.

---

### Journey 5: AI Cold Outreach & Gmail Dispatch

*Use this journey to craft tailored cold emails using Web ChatGPT and send them directly via Gmail.*

```
Discovered Post ──> [ ✨ Generate Mail ] ──> Web ChatGPT (Custom GPT)
                                                      │
                                             Tailored Cold Pitch
                                                      │
                                          Review & Edit in Drawer
                                                      │
                              ┌───────────────────────┴───────────────────────┐
                              ▼                                               ▼
                     [ 🚀 Send Directly ]                             [ ✉️ Open in Gmail ]
                    (Silent Background Send)                         (Inspect in Browser)
```

1. In the sidebar, click **Review & Drafts** (`tabReview`).
2. **Workspace Layout**:
   - The left side shows all pending and generated applications in a full-width table.
   - Click any candidate row to open the **Sticky Right-Side Drawer**.
3. **Generating a Cold Email**:
   - Click **`[ ✨ Generate Mail from JD ]`** in the drawer header.
   - Reach activates your persistent ChatGPT session, injects your candidate profile and the job description via synthetic paste, and extracts a customized subject line and email pitch.
4. **Editing Your Pitch**:
   - The generated subject line and body text appear in the drawer. You can edit any sentence directly.
5. **Sending via Gmail**:
   - **Send Directly (`🚀`)**: Automatically opens your Gmail session in the background, attaches your active resume PDF, fills the recipient and subject, and dispatches the email.
   - **Open in Gmail (`✉️`)**: Opens a visible Firefox window with the compose window pre-filled and resume attached so you can do a final manual check before clicking Send.
6. The dispatched application automatically moves to **Sent & History**.

---

### Journey 6: Dual-Option Dismissal & Blacklist Management

*Use this journey to dismiss irrelevant jobs without accidentally blacklisting developer roles.*

```
                      Job Dismissal Action
                               │
               ┌───────────────┴───────────────┐
               ▼                               ▼
        "Dismiss Only"          "Dismiss & Add to Dismissed Roles"
               │                               │
    Removes post from table;        Removes post AND permanently
    title remains eligible for      blacklists title in dismissed_roles
    future crawler discovery.       so future crawlers auto-skip it.
```

1. **When Dismissing a Job**:
   - Click the `✕ Dismiss` button on any row, or select multiple jobs and click `✕ Dismiss Selected`.
   - The **Dismiss Confirmation Modal** opens.
2. **Choosing Your Dismissal Option**:
   - **Option 1: `Dismiss Only`**: Dismisses this specific posting (moves it to Others history). Future crawlers can still find and present similar jobs.
   - **Option 2: `🚫 Dismiss & Add to Dismissed Roles`**: Dismisses the posting **and** adds the job title (e.g. *"Senior Java Architect"*) to your permanent blacklist. All future crawlers will auto-skip postings matching this title.
3. **Core Tech Title Protection**:
   - Reach includes hardcoded safeguards (`is_protected_tech_role`). If you accidentally try to blacklist core roles like *"Full Stack Developer"* or *"Backend Engineer"*, Reach dismisses the job post only and protects the core developer title from being blacklisted.
4. **Managing Your Blacklist**:
   - In the sidebar, click **Dismissed Roles** (`tabDismissedRoles`).
   - You can search blacklisted titles, filter by source, and click `Restore` anytime to unblock a role.

---

### Journey 7: Queue Monitoring, Crash Recovery & Memory Tuning

*Use this journey to manage concurrency, recover interrupted queues, and optimize system performance.*

### 1. Concurrency Modes & Strain Governor
In the **Task Drawer** header, select your concurrency mode:
- **Sequential (1x)**: Runs one task at a time. Ideal for low-memory setups or running tasks in the background while working.
- **Balanced (2x)**: Allows parallel execution across different domain lanes (e.g. LinkedIn scraper + Indeed scraper).
- **Turbo (3x)**: Maximum parallel throughput across separate domains.
- **Memory Headroom Guard**: If available RAM falls below **1,000 MB**, Reach automatically defers launching parallel workers until memory pressure normalizes.

### 2. Interactive Crash Recovery
If your computer reboots, crashes, or the server process terminates while tasks are running:
1. Start the server again (`python run.py`) and open the dashboard.
2. The server boots into a **quiet idle state** (zero tasks auto-launched).
3. The **Interactive Recovery Modal** appears automatically:
   - Displays all preserved tasks from your previous session.
   - In-flight tasks that were interrupted mid-run are highlighted with a `⚡ Interrupted (Will Rerun)` badge at the head of the list.
4. **Choose Your Action**:
   - Click **`Yes, Continue Tasks`**: Immediately disables the button and resumes all tasks in sequence.
   - Click **`Close & Discard`**: Wipes the saved queue; zero browser processes are launched.

### 3. System Memory Tuning
Open the **Settings Modal (`⚙️`)**:
- **Status Polling Interval**: Adjust how often Reach checks the backend for progress updates:
  - `1s`: Fastest real-time updates.
  - `3s (Default)`: Balanced responsiveness.
  - `10s` / `30s`: Ultra-low CPU/memory usage.
- **Automatic Background Throttling**: When you switch to another browser tab or minimize Reach, polling automatically drops to **30 seconds**, reducing background CPU and network activity to near-zero.

---

## 5. Pro Tips, Safety Guidelines & FAQ

### Pro Tips for High-Signal Outreach
1. **Target Specific Regional Hubs**: Instead of scraping globally, target specific hubs like `Dubai`, `Riyadh`, `Bengaluru`, or `Kochi` to find fresh hiring posts with lower applicant volume.
2. **Review Drafts Side-by-Side**: Always review AI-generated pitches in the docked drawer before sending to verify that project highlights align with the job requirements.
3. **Use the Question Bank**: The more answers you save in your Question Bank, the higher your auto-apply success rate will be for complex Easy Apply applications.

### Safety Guidelines
- **Always Keep Pacing Enabled**: Keep Easy Apply pacing on `Safe (45-75s)`. Rushing applications through LinkedIn triggers anti-bot checkpoints.
- **Avoid Simultaneous Same-Domain Logins**: Reach enforces domain mutexes automatically so only one worker touches LinkedIn or Indeed at any given time.
- **Use Persistent Headless Mode**: Once your Firefox profile is logged in, toggle **Headless Mode** on in the sidebar footer to run automation silently in the background without popups.

### Frequently Asked Questions (FAQ)

**Q: Where are my login credentials stored?**  
A: Reach never asks for or stores your passwords. All logins reside in your local Firefox profile at `~/.playwright_firefox_profile`, exactly like a standard desktop browser.

**Q: What happens if a task fails or is stopped?**  
A: Open **Sent & History** in the sidebar and click the **Activity Logs** sub-tab. Every run is logged with timestamps and error descriptions, complete with a 1-click **Retry** button.

**Q: How do I change my resume?**  
A: In the sidebar footer, look for the **Active Resume** pill. Click the upload icon (`↑`) to select a new PDF file from your computer. Reach updates the configured path immediately.

**Q: Can I run Reach overnight?**  
A: Yes! Use the **Bulk Search (CSV)** modal in Easy Apply or queue multiple crawlers. With the PC Strain Governor and Crash Recovery active, Reach processes tasks sequentially while monitoring memory headroom.
