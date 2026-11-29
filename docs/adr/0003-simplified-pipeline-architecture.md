# ADR 0003: Simplified Pipeline Architecture & Single-Worker PostgreSQL Queue

## Status
Accepted (Supersedes ADR 0002)

## Context
ADR 0002 introduced a complex multi-lane concurrency architecture in `src/services/automation_tasks.py` featuring three user-selectable modes (`sequential`, `balanced`, `turbo`), OS-specific memory polling (`vm_stat`), domain mutexes, lane-partitioned browser profile directories, and dual filesystem JSON persistence files (`.task_queue_state.json` and `.task_queue_backup.json`).

In production practice, this architecture introduced significant liabilities without matching benefit:
1. **Unused Complexity**: Production telemetry and user patterns confirmed the mode switch is never used. Real workloads run sequentially or with a single active browser automation task.
2. **Profile & Authentication Fragmentation**: Partitioning profile directories across lanes (`~/.playwright_firefox_profile_ai_outreach`, `~/.playwright_firefox_profile_linkedin`) fragmented session cookies and logins, causing session drops and maintenance friction.
3. **Platform Incompatibility**: The `vm_stat` memory check is macOS-specific, preventing clean cross-platform execution on Linux and Windows.
4. **Split Source of Truth**: Tracking task queue state across filesystem JSON files while simultaneously persisting history in PostgreSQL (`activity_logs`) resulted in ghost tasks, lock desynchronization, and complex crash recovery logic.

## Decision
We replace the multi-lane concurrency manager with a **unified, resilient single-worker queue backed entirely by PostgreSQL**:

1. **Single Worker Execution Model**:
   - The queue operates with a single worker thread pulling tasks from the database.
   - At most one browser automation task runs at any time, eliminating profile lock contention, memory exhaustion risks, and multi-session anti-bot detection.

2. **Database as Single Source of Truth (`tasks` table)**:
   - All tasks (queued, running, completed, failed, cancelled) reside directly in the database (`tasks` table, transitioning from `activity_logs`).
   - File-based JSON state files (`.task_queue_state.json`, `.task_queue_backup.json`) and complex file locks are eliminated.
   - Server restart recovery is handled with a simple startup query marking lingering `running` tasks as `cancelled` or offering prompt recovery.

3. **Unified Browser Profile**:
   - A single Playwright Firefox profile directory stored in the standard OS app-data location (`~/Library/Application Support/Reach` on macOS, `%APPDATA%\Reach` on Windows, `~/.local/share/reach` on Linux).
   - Stale `.parentlock` and `lock` files are cleaned automatically at startup before browser launch.

4. **Runner Registry**:
   - Simple function mapping registry (`runner_name -> callable`) decoupled from UI concepts.
   - Both REST API endpoints and CLI commands dispatch tasks through this single unified queue.

5. **Dry-Run Guard**:
   - Standardized `REACH_DRY_RUN=1` environment switch respected across all automation runners (Gmail direct send, LinkedIn Easy Apply, Indeed Apply) to prevent accidental real submissions during development and automated testing.

## Consequences
- **Positive**:
  - Code footprint in task management is reduced by ~70%, eliminating over 500 lines of complex threading and memory calculation code.
  - Full cross-platform compatibility across macOS, Linux, and Windows.
  - Zero risk of SQLite profile collisions or authentication state divergence.
  - Reliable ACID task state management with zero orphaned JSON queue files.
- **Negative / Trade-offs**:
  - Independent tasks (e.g. ChatGPT drafting and LinkedIn job search) do not run concurrently, but queued sequentially. Given real job search pacing limits and human review patterns, sequential throughput is more than sufficient.
