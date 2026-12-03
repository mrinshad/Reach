# Reach API v2 Route Map (Step 5.1)

Maps every one of the **78 baseline paths** (`86` HTTP method entries in `docs/redesign/baseline/openapi.json`) to the 5 **`/api/v2`** routers (`jobs`, `outreach`, `apply`, `activity`, `settings`) per `docs/redesign/REDESIGN_PLAN.md` and `docs/redesign/IMPLEMENTATION_PLAN.md`.

## Approved Design Rules & Payload Guarantees
- **Stage-native contracts**: All v2 endpoints read and write `stage` (plus `source`, `route`), never legacy `status` or `category`.
- **Single + batch pairs merged**: Single-item mutations merge into batch routes accepting `{ids: [...]}` or `{keys: [...]}`.
- **Push notifications & `sw.js` preserved**: `/sw.js` is kept in Stage 6.8 and only retired if explicitly directed by the user.
- **Deliberate retirement of concurrency routes**: `/api/tasks/concurrency` and `/api/settings/concurrency` are retired because Reach uses a single sequential queue (ADR 0003).
- **Previous-stage revert**: `POST /api/v2/jobs/revert` restores the previous stage recorded before dismissal/outreach (`discovered` if unknown), rather than hardcoding `draft`.
- **Explicit clear scope**: `POST /api/v2/activity/queue/clear` keeps `tasks/clear` and `queue/clear` distinct via `scope: "active" | "pending"`.
- **Unified payload backward-compatibility**: All unified payloads preserve every legacy parameter:
  - `POST /api/v2/jobs/crawl`: `source`, `query` (or `search_query`), `location`, `time_filter`, `cycles`, `max_jobs` (or `limit`), `pacing`, `items` (batch keyword list).
  - `POST /api/v2/jobs/dismiss`: `ids`, `reason`, `add_to_dismissed_roles` (boolean; alias `blacklist_role` also accepted).
  - `POST /api/v2/apply/easy-apply`: `ids`, `all_screened`, `all_ready`, `pacing`.
  - `POST /api/v2/apply/indeed`: `ids`, `all_ready`, `pacing`.
  - `POST /api/v2/apply/questions/answer`: `limit`, `delay`, `headless`, `feed_then_answer` (syncs newly approved Q&A pairs to ChatGPT before answering `PENDING` questions).
  - `POST /api/v2/activity/logs/delete`: `ids`, `clear_all` (delete-all logs; alias `delete_all` also accepted).
- **Parallel existence during Stages 5–6**: Legacy `/api/*` routes remain mounted until Stage 7.2 so the current UI keeps working until Stage 6 switches `/` over.

## Target V2 Router Summary
1. `reach/api/jobs.py` (`/api/v2/jobs`) — **24 baseline paths -> 12 endpoints** (11 paths)
2. `reach/api/outreach.py` (`/api/v2/outreach`) — **7 baseline paths -> 5 endpoints** (5 paths)
3. `reach/api/apply.py` (`/api/v2/apply`) — **11 baseline paths -> 9 endpoints** (8 paths, including new `POST /api/v2/apply/questions/answer`)
4. `reach/api/activity.py` (`/api/v2/activity`) — **24 baseline paths -> 16 endpoints** (16 paths + 2 retired concurrency paths)
5. `reach/api/settings.py` (`/api/v2/settings`) — **9 baseline paths -> 10 endpoints** (8 paths)
6. Root shell (`/`, `/index.html`, `/sw.js`) — **3 baseline paths -> 2 paths kept** (`/`, `/sw.js`) + 1 alias merged (`/index.html` -> `/`)

---

## Complete Route Map (All 78 Baseline Paths)

### A. Shell & Static (3 baseline paths -> 2 paths kept, 1 alias merged)

| # | Old Route(s) | New Destination | Disposition | Notes |
|---|---|---|---|---|
| 1 | `GET`, `HEAD` `/` | `GET`, `HEAD` `/` | Kept | Serves UI shell (switches to new UI at Step 6.9) |
| 2 | `GET`, `HEAD` `/index.html` | merged into `/` | Merged | Shell alias until Stage 7.2 |
| 3 | `GET`, `HEAD` `/sw.js` | `GET`, `HEAD` `/sw.js` | Kept | Service Worker & push notifications preserved through Stage 6.8+ unless user directs removal |

### B. Jobs & Crawlers — `reach/api/jobs.py` (24 baseline paths -> 12 endpoints / 11 paths)

| # | Old Route(s) | New Destination | Disposition | Preserved Params / Notes |
|---|---|---|---|---|
| 4 | `GET /api/posts` | `GET /api/v2/jobs` | Replaced | `stage`, `source`, `route`, `search`, `exp`, `location`, `reason`, `page`, `limit`, `sort` |
| 5 | `GET`, `PUT /api/posts/{post_id}` | `GET`, `PUT /api/v2/jobs/{job_id}` | Replaced | Reads stage-native detail (`GET`); updates draft subject/body/contacts/notes (`PUT`) |
| 6 | `POST /api/posts/manual` | `POST /api/v2/jobs/manual` | Replaced | Manual JD ingestion with automatic `screening/` parsing |
| 7 | `GET /api/locations` | `GET /api/v2/jobs/locations` | Replaced | Distinct locations filter list |
| 8 | `GET /api/reasons` | `GET /api/v2/jobs/reasons` | Replaced | Distinct rejection/unsuitable reasons filter list |
| 9 | `POST /api/posts/{post_id}/move-to-review` | merged into `POST /api/v2/jobs/stage` | Merged | `{ids: [id], stage: "draft", route: "email"}` |
| 10 | `POST /api/posts/{post_id}/mark-sent` | merged into `POST /api/v2/jobs/stage` | Merged | `{ids: [id], stage: "applied_email"}` |
| 11 | `POST /api/posts/{post_id}/revert` | merged into `POST /api/v2/jobs/revert` | Merged | Restores previous stage (`discovered` if unknown) for `{ids: [id]}` |
| 12 | `POST /api/posts/revert-batch` | `POST /api/v2/jobs/revert` | Unified | Restores previous stage (`discovered` if unknown) for `{ids: [...]}` |
| 13 | `POST /api/posts/{post_id}/status` | merged into `POST /api/v2/jobs/stage` | Merged | `{ids: [id], stage, reason?, add_to_dismissed_roles?}` |
| 14 | `POST /api/posts/status-batch` | `POST /api/v2/jobs/stage` | Unified | Single & batch stage updates using `set_stage()` |
| 15 | `POST /api/posts/{post_id}/reject` | merged into `POST /api/v2/jobs/dismiss` | Merged | `{ids: [id], reason?, add_to_dismissed_roles?}` |
| 16 | `POST /api/posts/reject-batch` | `POST /api/v2/jobs/dismiss` | Unified | Dual-option dismiss (`{ids, reason, add_to_dismissed_roles}`) |
| 17 | `POST /api/posts/{post_id}/spam` | `POST /api/v2/jobs/spam` | Unified | `{ids: [id], reason?}` marks `stage="spam"` |
| 18 | `GET /api/scrapers` | `GET /api/v2/jobs/scrapers` | Replaced | Lists registered sources from `reach.sources.registry` |
| 19 | `POST /api/scrape` | `POST /api/v2/jobs/crawl` | Unified | `{source, query, location, time_filter, cycles, max_jobs, pacing, items?}` |
| 20 | `POST /api/scrape/batch` | merged into `POST /api/v2/jobs/crawl` | Merged | `{source, items, location, time_filter, cycles, max_jobs, pacing}` |
| 21 | `POST /api/scrape/infopark` | merged into `POST /api/v2/jobs/crawl` | Merged | `{source: "infopark", ...}` |
| 22 | `POST /api/scrape/linkedin` | merged into `POST /api/v2/jobs/crawl` | Merged | `{source: "linkedin_posts", query, location, time_filter, cycles, max_jobs}` |
| 23 | `POST /api/scrape/linkedin/batch` | merged into `POST /api/v2/jobs/crawl` | Merged | `{source: "linkedin_posts", items, location, time_filter, cycles, max_jobs}` |
| 24 | `POST /api/scrape/easy-apply` | merged into `POST /api/v2/jobs/crawl` | Merged | `{source: "linkedin_jobs", query, location, time_filter, cycles, max_jobs, pacing}` |
| 25 | `POST /api/scrape/easy-apply/batch` | merged into `POST /api/v2/jobs/crawl` | Merged | `{source: "linkedin_jobs", items, location, time_filter, cycles, max_jobs, pacing}` |
| 26 | `POST /api/scrape/indeed-apply` | merged into `POST /api/v2/jobs/crawl` | Merged | `{source: "indeed", query, location, time_filter, cycles, max_jobs, pacing}` |
| 27 | `POST /api/scrape/indeed-apply/batch` | merged into `POST /api/v2/jobs/crawl` | Merged | `{source: "indeed", items, location, time_filter, cycles, max_jobs, pacing}` |

### C. Outreach & Dispatch — `reach/api/outreach.py` (7 baseline paths -> 5 endpoints / 5 paths)

| # | Old Route(s) | New Destination | Disposition | Preserved Params / Notes |
|---|---|---|---|---|
| 28 | `POST /api/generate-email/{post_id}` | merged into `POST /api/v2/outreach/generate` | Merged | `{ids: [id], force?: bool}` |
| 29 | `POST /api/generate-batch` | `POST /api/v2/outreach/generate` | Unified | `{ids: [...], force?: bool}` |
| 30 | `POST /api/send-direct/{post_id}` | merged into `POST /api/v2/outreach/send` | Merged | `{ids: [id]}` |
| 31 | `POST /api/send-batch` | `POST /api/v2/outreach/send` | Unified | `{ids: [...]}` (`REACH_DRY_RUN=1` safe) |
| 32 | `POST /api/send-preflight` | `POST /api/v2/outreach/preflight` | Replaced | Checks daily quota & 30-day recipient cooldown |
| 33 | `POST /api/open-gmail/{post_id}` | `POST /api/v2/outreach/{job_id}/open-gmail` | Replaced | Opens populated Gmail compose window for one job |
| 34 | `POST /api/direct-outreach` | `POST /api/v2/outreach/direct` | Replaced | `recipient_email`, `company_name`, `location`, `subject`, `body`, `mode` |

### D. Apply & Question Bank — `reach/api/apply.py` (11 baseline paths -> 9 endpoints / 8 paths)

| # | Old Route(s) | New Destination | Disposition | Preserved Params / Notes |
|---|---|---|---|---|
| 35 | `POST /api/easy-apply/{post_id}` | merged into `POST /api/v2/apply/easy-apply` | Merged | `{ids: [id], pacing?: "safe"}` |
| 36 | `POST /api/easy-apply/batch` | `POST /api/v2/apply/easy-apply` | Unified | `{ids?, all_screened?: bool, all_ready?: bool, pacing?: "safe"}` |
| 37 | `POST /api/indeed-apply/{post_id}` | merged into `POST /api/v2/apply/indeed` | Merged | `{ids: [id], pacing?: "safe"}` |
| 38 | `POST /api/indeed-apply/batch` | `POST /api/v2/apply/indeed` | Unified | `{ids?, all_ready?: bool, pacing?: "safe"}` (Experimental) |
| 39 | `GET /api/easy-apply/rate-limit-status` | `GET /api/v2/apply/rate-limit` | Replaced | Active cooldown & safeguard pause status |
| 40 | `POST /api/easy-apply/rate-limit-resume` | `POST /api/v2/apply/rate-limit/resume` | Replaced | Clears safeguard pause banner immediately |
| 41 | `GET /api/easy-apply/questions` | `GET /api/v2/apply/questions` | Replaced | `category`, `search`, `status`, `sort_by`, `from_date`, `to_date` |
| 42 | `POST /api/easy-apply/questions/create` | `POST /api/v2/apply/questions` | Replaced | `question`, `category`, `answer`, `default_placeholder`, `options` |
| 43 | `POST /api/easy-apply/questions/answers` | `POST /api/v2/apply/questions/answers` | Replaced | `{answers: {key: val}}` (`status = 'ANSWERED'`) |
| 44 | `DELETE /api/easy-apply/questions/{key}` | merged into `POST /api/v2/apply/questions/delete` | Merged | `{keys: [key]}` |
| 45 | `POST /api/easy-apply/questions/delete-batch` | `POST /api/v2/apply/questions/delete` | Unified | `{keys: [...]}` marks tombstones (`status = 'DELETED'`) |
| *New* | *(replaces CLI-only gap)* | `POST /api/v2/apply/questions/answer` | New | `{limit?, delay?, headless?, feed_then_answer?: bool}` enqueues DB-first AI answering |

### E. Activity, Queue, Stats & Health — `reach/api/activity.py` (24 baseline paths -> 16 endpoints / 16 paths + 2 retired)

| # | Old Route(s) | New Destination | Disposition | Preserved Params / Notes |
|---|---|---|---|---|
| 46 | `GET /api/stats` | `GET /api/v2/activity/stats` | Replaced | Top-strip 4 KPIs (sent today, drafts ready, needs answers, tasks queued) + stage counts |
| 47 | `GET /api/analytics` | `GET /api/v2/activity/analytics` | Replaced | Daily charts & conversion metrics |
| 48 | `GET /api/health` | `GET /api/v2/activity/health` | Replaced | DB + LinkedIn/Gmail/ChatGPT/Indeed session health probes |
| 49 | `GET /api/tasks/status` | `GET /api/v2/activity/queue` | Replaced | Active task, queued tasks, pause state & live logs |
| 50 | `POST /api/tasks/pause` | `POST /api/v2/activity/queue/pause` | Unified | `{task_id?}` pauses current sequential task |
| 51 | `POST /api/tasks/active/pause/{task_id}` | merged into `POST /api/v2/activity/queue/pause` | Merged | `{task_id}` |
| 52 | `POST /api/tasks/resume` | `POST /api/v2/activity/queue/resume` | Replaced | `{task_id?}` resumes paused sequential task |
| 53 | `POST /api/tasks/cancel` | `POST /api/v2/activity/queue/cancel` | Unified | `{task_id?, scope?}` cancels active, paused, or queued task |
| 54 | `POST /api/tasks/active/cancel/{task_id}` | merged into `POST /api/v2/activity/queue/cancel` | Merged | `{task_id}` |
| 55 | `POST /api/tasks/paused/cancel/{task_id}` | merged into `POST /api/v2/activity/queue/cancel` | Merged | `{task_id}` |
| 56 | `POST /api/tasks/queue/cancel/{task_id}` | merged into `POST /api/v2/activity/queue/cancel` | Merged | `{task_id}` |
| 57 | `POST /api/tasks/clear` | `POST /api/v2/activity/queue/clear` (`scope="active"`) | Unified | Clears finished/active task state (`{scope: "active"}`) |
| 58 | `POST /api/tasks/queue/clear` | `POST /api/v2/activity/queue/clear` (`scope="pending"`) | Unified | Clears queued pending tasks (`{scope: "pending"}`) |
| 59 | `GET /api/tasks/recovery-status` | `GET /api/v2/activity/recovery` | Replaced | Leftover interrupted/queued rows in `tasks` |
| 60 | `POST /api/tasks/recovery/resume` | `POST /api/v2/activity/recovery/resume` | Replaced | Re-queues interrupted recovered tasks |
| 61 | `POST /api/tasks/recovery/discard` | `POST /api/v2/activity/recovery/discard` | Replaced | Discards recovered tasks |
| 62 | `POST /api/tasks/concurrency` | *(retired)* | Retired | Sequential-only queue (ADR 0003); deliberately removed |
| 63 | `POST /api/settings/concurrency` | *(retired)* | Retired | Sequential-only queue (ADR 0003); deliberately removed |
| 64 | `GET`, `DELETE /api/activity-logs` | `GET /api/v2/activity/logs` (`DELETE` -> `/logs/delete`) | Split/Merged | `GET` lists runs from `tasks`; `DELETE` maps to `POST /api/v2/activity/logs/delete` (`{clear_all: true}`) |
| 65 | `GET /api/activity-logs/counts` | `GET /api/v2/activity/logs/counts` | Replaced | Count pills by task type/status |
| 66 | `GET`, `DELETE /api/activity-logs/{log_id}` | `GET /api/v2/activity/logs/{log_id}` (`DELETE` -> `/logs/delete`) | Split/Merged | `GET` returns run log detail; `DELETE` maps to `POST /api/v2/activity/logs/delete` (`{ids: [log_id]}`) |
| 67 | `POST /api/activity-logs/delete-batch` | `POST /api/v2/activity/logs/delete` | Unified | `{ids?: [...], clear_all?: bool}` |
| 68 | `POST /api/tasks/reexecute/{log_id}` | merged into `POST /api/v2/activity/logs/retry` | Merged | `{ids: [log_id], mode?}` |
| 69 | `POST /api/tasks/reexecute-batch` | `POST /api/v2/activity/logs/retry` | Unified | `{ids: [...], mode?}` |

### F. Settings, Auth & Dismissed Roles — `reach/api/settings.py` (9 baseline paths -> 10 endpoints / 8 paths)

| # | Old Route(s) | New Destination | Disposition | Preserved Params / Notes |
|---|---|---|---|---|
| 70 | `GET`, `POST /api/settings` | `GET`, `POST /api/v2/settings` | Replaced | All DB config keys (`resume_path`, `search_query`, `search_location`, `chatgpt_url`, `chatgpt_question_url`, `pacing_*`, `headless`, `easy_apply_cycles`, `crawler_cycles`, `status_sync_interval`) |
| 71 | `POST /api/settings/headless` | `POST /api/v2/settings/headless` | Replaced | `{headless: bool}` 1-click toggle |
| 72 | `POST /api/resume/upload` | `POST /api/v2/settings/resume` | Replaced | Multipart PDF upload & active resume path update |
| 73 | `POST /api/tasks/login/{service}` | `POST /api/v2/settings/login/{service}` | Replaced | Opens headed Firefox window for `linkedin`, `gmail`, `chatgpt`, `indeed`, `all` |
| 74 | `GET`, `POST /api/dismissed-roles` | `GET`, `POST /api/v2/settings/dismissed-roles` | Replaced | `GET` (`source`, `search`, `sort`); `POST` adds dismissed role |
| 75 | `GET /api/dismissed-roles/stats` | `GET /api/v2/settings/dismissed-roles/stats` | Replaced | Counts by source in `dismissed_roles` |
| 76 | `POST /api/dismissed-roles/sync` | `POST /api/v2/settings/dismissed-roles/sync` | Replaced | Syncs dismissed roles from historical records |
| 77 | `DELETE /api/dismissed-roles/{role_id}` | merged into `POST /api/v2/settings/dismissed-roles/delete` | Merged | `{ids: [role_id]}` |
| 78 | `POST /api/dismissed-roles/delete-batch` | `POST /api/v2/settings/dismissed-roles/delete` | Unified | `{ids: [...]}` |
