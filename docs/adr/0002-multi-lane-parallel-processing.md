# ADR 0002: Multi-Lane Parallel Processing with Hardware Safeguards & Domain Mutexes

## Status
Superseded by [ADR 0003](0003-simplified-pipeline-architecture.md)

## Context
Reach automates recruitment tasks across multiple services: LinkedIn Easy Apply, LinkedIn hiring post crawling, Indeed job applications, and ChatGPT AI outreach email generation. Previously, all tasks were executed through a single sequential FIFO queue. As the volume of discovered jobs grew, sequential execution created bottlenecks (e.g. an AI drafting batch waiting for a 30-minute LinkedIn crawl to complete).

However, unconstrained parallel execution carries severe risks:
1. **Hardware Exhaustion (OOM Panics)**: Playwright browser processes require significant memory. On user hardware with constrained RAM and disk swap, spawning multiple concurrent browser instances previously triggered Out-Of-Memory (OOM) kernel panics and machine reboots.
2. **Account Rate Limits & Anti-Bot Bans**: Concurrently executing multiple tasks on the same platform (e.g. two concurrent LinkedIn sessions on the same account/IP) triggers rapid account restrictions and captchas.
3. **Browser Profile Locking**: Playwright persistent contexts lock the SQLite database and `.parentlock` in the user profile directory. Concurrently launching two browser instances against the same profile directory results in process crashes.
4. **Queue Volatility**: Unhandled server reloads or system reboots risked dropping in-flight and pending queued tasks.

## Decision
We implemented a **Multi-Lane Concurrency Architecture** within `src/services/automation_tasks.py` governed by the following core decisions:

1. **Conservative Default (`sequential`)**:
   - The default concurrency mode is locked to `sequential` (1 concurrent worker) to ensure zero risk of memory pressure or system instability.
   - Users can opt-in to `balanced` (2 workers) or `turbo` (3 workers) via the Task Drawer UI when their hardware has adequate headroom.

2. **Domain-Specific Isolation Lanes & Mutex Locks**:
   - Tasks are automatically classified into four distinct execution lanes: `linkedin`, `indeed`, `ai_outreach`, and `general`.
   - Each lane is protected by an independent `threading.Lock`. Even under `turbo` mode, **at most one task per platform** can run simultaneously. Two LinkedIn tasks will never execute concurrently.

3. **Native Hardware RAM Protection Guard**:
   - Before dispatching any parallel worker beyond the first task, the engine queries macOS native `vm_stat` to calculate free/inactive memory pages.
   - If available RAM falls below the 600MB safety threshold, parallel dispatch is deferred automatically until memory pressure subsides.

4. **Browser Profile Directory Partitioning**:
   - Persistent Firefox contexts use lane-partitioned profile directories (`~/.playwright_firefox_profile_{lane}`) or auto-cleaned cloned profiles, preventing `.parentlock` collisions.

5. **Thread-Local State & Non-Intrusive Task Control**:
   - Worker execution state is bound to `_thread_local` (`current_run_id`, `current_lane`).
   - Scraper runner functions require zero signature changes to operate in parallel.
   - Per-task cancellation (`POST /api/tasks/active/cancel/{id}`) and lane-aware live log tabs allow independent task control.

6. **Persistent Queue State & Crash Revival**:
   - The queue is atomically mirrored to `src/.task_queue_backup.json` upon every change.
   - On server startup or after unexpected system reboots, pending tasks are automatically restored and queued for execution.

## Consequences
- **Positive**:
  - Significant throughput gains across independent domains (e.g. ChatGPT drafting runs in parallel while LinkedIn crawls proceed).
  - Absolute protection against concurrent multi-session account bans via domain mutexes.
  - Zero memory bloat by default; automatic hardware throttling prevents system restarts.
  - Resilience against crashes through atomic queue persistence.
  - Zero third-party dependencies added (relies on Python standard library `threading` and native macOS tools).
- **Negative / Trade-offs**:
  - Running parallel browser tasks in `turbo` mode on low-spec hardware can still cause system sluggishness if the user manually overrides defaults while other heavy desktop apps are open.
