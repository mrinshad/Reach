/**
 * Reach — Real-time Task Drawer, Execution Queue, Log Streaming & Alerts
 * (src/static/js/tasks.js)
 */

function startTaskPolling() {
  if (state.pollingTimer) clearInterval(state.pollingTimer);
  const syncSec = (state.config && typeof state.config.status_sync_interval === 'number')
    ? Math.max(1, state.config.status_sync_interval)
    : 1.5;
  const pollIntervalMs = Math.round(syncSec * 1000);
  state.pollingTimer = setInterval(pollTaskStatus, pollIntervalMs);
  pollTaskStatus();
}

function stopTaskPolling() {
  if (state.pollingTimer) {
    clearInterval(state.pollingTimer);
    state.pollingTimer = null;
  }
}

async function pollTaskStatus() {
  try {
    const res = await fetch('/api/tasks/status');
    if (!res.ok) return;
    const task = await res.json();

    const card = document.getElementById('liveTaskCard');
    const titleEl = document.getElementById('taskTitle');
    const subEl = document.getElementById('taskSubtitle');
    const countEl = document.getElementById('taskCounterPill');
    const fillEl = document.getElementById('taskProgressFill');
    const logsEl = document.getElementById('logsStream');

    if (!card || !titleEl || !subEl || !countEl || !fillEl || !logsEl) return;

    // Toggle visibility of stop/cancel, pause/resume and retry buttons
    const cancelBtn = document.getElementById('btnCancelActiveTask');
    const retryBtn = document.getElementById('btnRetryActiveTask');
    const logsCancelBtns = document.querySelectorAll('.logs-cancel-btn');
    const pauseBtn = document.getElementById('btnPauseActiveTask');
    const logsPauseBtn = document.getElementById('logsPauseBtn');
    const iconPause = document.getElementById('iconPauseTask');
    const iconResume = document.getElementById('iconResumeTask');
    const labelPause = document.getElementById('labelPauseTask');
    const logsPauseLabel = document.getElementById('logsPauseLabel');
    const pulseRing = document.querySelector('.pulse-ring');

    const isRunning = task.status === 'running';
    const isPaused = task.status === 'paused';
    const isActive = isRunning || isPaused;

    if (cancelBtn) cancelBtn.style.display = isActive ? 'inline-flex' : 'none';
    logsCancelBtns.forEach(btn => btn.style.display = isActive ? 'inline-flex' : 'none');

    if (pauseBtn) {
      pauseBtn.style.display = isActive ? 'inline-flex' : 'none';
      if (isPaused) {
        pauseBtn.classList.add('paused');
        if (iconPause) iconPause.classList.add('hidden');
        if (iconResume) iconResume.classList.remove('hidden');
        if (labelPause) labelPause.textContent = 'Resume';
      } else {
        pauseBtn.classList.remove('paused');
        if (iconPause) iconPause.classList.remove('hidden');
        if (iconResume) iconResume.classList.add('hidden');
        if (labelPause) labelPause.textContent = 'Pause';
      }
    }

    if (logsPauseBtn) {
      logsPauseBtn.style.display = isActive ? 'inline-flex' : 'none';
      if (isPaused) {
        logsPauseBtn.classList.add('paused');
        if (logsPauseLabel) logsPauseLabel.textContent = 'Resume';
      } else {
        logsPauseBtn.classList.remove('paused');
        if (logsPauseLabel) logsPauseLabel.textContent = 'Pause';
      }
    }

    if (pulseRing) {
      if (isPaused) {
        pulseRing.classList.add('paused');
      } else {
        pulseRing.classList.remove('paused');
      }
    }

    // Sync Concurrency Mode selector
    const concSel = document.getElementById('selectConcurrencyMode');
    if (concSel && task.concurrency_mode && document.activeElement !== concSel) {
      concSel.value = task.concurrency_mode;
    }

    // Render Secondary Active Parallel Tasks (if multiple running)
    const multiList = document.getElementById('multiActiveTasksList');
    if (multiList) {
      if (task.active_tasks && task.active_tasks.length > 1) {
        multiList.classList.remove('hidden');
        const secondary = task.active_tasks.slice(1);
        multiList.innerHTML = secondary.map(t => `
          <div class="multi-active-task-card" id="activeTask_${escapeHtml(t.id)}">
            <div class="multi-active-task-info">
              <span class="multi-active-lane-badge">${escapeHtml(t.lane || 'lane')}</span>
              <strong style="color: var(--text-main); font-size: 0.8rem;">${escapeHtml(t.short_name || t.task_name)}</strong>
              <span style="color: var(--text-dim); font-size: 0.72rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${escapeHtml(t.current_step || '')}</span>
            </div>
            <div style="display: flex; align-items: center; gap: 0.35rem; flex-shrink: 0;">
              <span class="task-counter-pill" style="font-size: 0.65rem; padding: 0.1rem 0.35rem;">${t.completed_items || 0} / ${t.total_items || 1}</span>
              <button class="btn-cancel-active-task" style="padding: 0.15rem 0.4rem; font-size: 0.68rem;" onclick="cancelSpecificActiveTask('${escapeHtml(t.id)}')" title="Stop this task">
                <span>Stop</span>
              </button>
            </div>
          </div>
        `).join('');
      } else {
        multiList.classList.add('hidden');
        multiList.innerHTML = '';
      }
    }

    if (task.log_id) {
      state.lastTaskLogId = task.log_id;
    }

    if (retryBtn) {
      if (!isActive && (task.status === 'error' || task.status === 'stopped') && state.lastTaskLogId) {
        retryBtn.classList.remove('hidden');
      } else {
        retryBtn.classList.add('hidden');
      }
    }

    // Render Paused Tasks Section
    const pausedSection = document.getElementById('taskPausedSection');
    const pausedBadge = document.getElementById('taskPausedCountBadge');
    const pausedList = document.getElementById('taskPausedList');
    const pausedTasks = task.paused_tasks || [];

    if (pausedSection && pausedList) {
      if (pausedTasks.length > 0) {
        pausedSection.classList.remove('hidden');
        if (pausedBadge) pausedBadge.textContent = pausedTasks.length;
        pausedList.innerHTML = pausedTasks.map(item => `
          <div class="task-paused-card" id="pausedTask_${escapeHtml(item.id)}">
            <div class="task-queue-card-left">
              <span class="queue-pos-badge" style="background: rgba(245, 158, 11, 0.2); color: #fbbf24;">⏸️ Paused</span>
              <div class="queue-card-info">
                <span class="queue-card-name" title="${escapeHtml(item.task_name)}">${escapeHtml(item.short_name || item.task_name)}</span>
                <span class="queue-card-snippet">${escapeHtml(item.current_step || (item.completed_items + ' / ' + item.total_items + ' completed'))}</span>
              </div>
            </div>
            <div class="task-queue-card-right">
              <button class="btn-resume-paused-task" onclick="resumeTask('${escapeHtml(item.id)}')" title="Resume this paused task">
                <svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor"><polygon points="5 3 19 12 5 21 5 3"/></svg>
                <span>Resume</span>
              </button>
              <button class="btn-cancel-queue-item" onclick="cancelPausedTask('${escapeHtml(item.id)}')" title="Cancel and discard paused task">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
              </button>
            </div>
          </div>
        `).join('');
      } else {
        pausedSection.classList.add('hidden');
        if (pausedBadge) pausedBadge.textContent = '0';
        pausedList.innerHTML = '';
      }
    }

    const queueSection = document.getElementById('taskQueueSection');
    const queueBadge = document.getElementById('taskQueueCountBadge');
    const queueList = document.getElementById('taskQueueList');
    const queue = task.queue || [];

    if (queueSection && queueList) {
      if (queue.length > 0) {
        queueSection.classList.remove('hidden');
        if (queueBadge) queueBadge.textContent = queue.length;
        queueList.innerHTML = queue.map((item, idx) => `
          <div class="task-queue-card" id="queueItem_${escapeHtml(item.id)}">
            <div class="task-queue-card-left">
              <span class="queue-pos-badge">#${idx + 1}</span>
              <div class="queue-card-info">
                <span class="queue-card-name" title="${escapeHtml(item.name)}">${escapeHtml(item.short_name || item.name)}</span>
                ${item.snippet ? `<span class="queue-card-snippet" title="${escapeHtml(item.snippet)}">${escapeHtml(item.snippet)}</span>` : ''}
              </div>
            </div>
            <div class="task-queue-card-right">
              ${item.eta_display ? `<span class="queue-eta-badge" title="Estimated duration: ${escapeHtml(item.eta_display)}">${escapeHtml(item.eta_display)}</span>` : ''}
              ${item.starts_in_display ? `<span class="queue-starts-in" title="Estimated start">${escapeHtml(item.starts_in_display)}</span>` : ''}
              <button class="btn-cancel-queue-item" onclick="cancelQueuedTask('${escapeHtml(item.id)}')" title="Cancel pending task">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
              </button>
            </div>
          </div>
        `).join('');
      } else {
        queueSection.classList.add('hidden');
        if (queueBadge) queueBadge.textContent = '0';
        queueList.innerHTML = '';
      }
    }

    const etaPill = document.getElementById('taskEtaPill');
    const etaText = document.getElementById('taskEtaText');

    if (isRunning || isPaused) {
      if (!state.pollingTimer) {
        state.pollingTimer = setInterval(pollTaskStatus, 1500);
      }
      card.classList.remove('hidden');
      titleEl.textContent = isPaused ? `${task.task_name || 'Task'} [Paused]` : task.task_name;
      subEl.textContent = isPaused ? (task.current_step || 'Task Paused — you can run other tasks in parallel') : task.current_step;

      const total = task.total_items || 1;
      const done = task.completed_items || 0;
      countEl.textContent = `${done} / ${total}`;

      if (etaPill && etaText) {
        if (isPaused) {
          etaText.textContent = 'Paused';
          etaPill.classList.remove('hidden');
        } else if (task.eta_display) {
          etaText.textContent = task.eta_display;
          etaPill.classList.remove('hidden');
        } else {
          etaPill.classList.add('hidden');
        }
      }

      const pct = Math.min(100, Math.round((done / total) * 100));
      fillEl.style.width = `${Math.max(5, pct)}%`;

      renderTaskLogs(task.logs);

      // Real-time update of all dashboard metrics & active tab view during task execution
      if (typeof fetchStats === 'function') fetchStats();

      // Dynamic table reload during progress (e.g. batch Easy Apply advancing completed items)
      if (state.lastCompletedItems !== done) {
        state.lastCompletedItems = done;
        if (state.activeTab === 'tabEasyApply' && typeof fetchEasyApplyPosts === 'function') {
          fetchEasyApplyPosts();
        }
      }

      state.lastHandledTaskKey = null;
    } else if (task.status === 'completed' || task.status === 'error' || task.status === 'stopped') {
      state.lastCompletedItems = null;
      if (etaPill) etaPill.classList.add('hidden');
      if (task.logs && task.logs.length > 0) {
        renderTaskLogs(task.logs);
      }
      const hasQueuedItems = (queue.length > 0);
      const taskEventKey = `${task.task_name}_${task.started_at}_${task.status}`;
      const isNewCompletion = (state.lastHandledTaskKey !== taskEventKey);

      if (isNewCompletion) {
        state.lastHandledTaskKey = taskEventKey;
        if (task.status === 'completed') {
          fillEl.style.width = '100%';
          let notifMsg = `${task.task_name || 'Automation'} completed successfully.`;
          if (task.crawl_stats) {
            const s = task.crawl_stats;
            subEl.textContent = `Crawled ${s.total_crawled || 0} posts • Added ${s.newly_added || 0} new • Skipped ${s.skipped_already_added || 0} existing`;
            notifMsg = `Crawled ${s.total_crawled || 0} posts: ${s.newly_added || 0} new jobs added, ${s.skipped_already_added || 0} existing skipped.`;
            showCrawlSummaryModal(task.task_name, s);
          } else {
            subEl.textContent = 'Completed successfully';
            if (task.completed_items) {
              notifMsg = `${task.task_name || 'Task'} finished: ${task.completed_items}/${task.total_items || task.completed_items} processed.`;
            }
          }

          if (typeof sendAppNotification === 'function') {
            sendAppNotification({
              title: task.task_name || 'Task Complete',
              message: notifMsg,
              type: 'success',
            });
          }
        } else if (task.status === 'stopped') {
          subEl.textContent = 'Task stopped';
          if (typeof sendAppNotification === 'function') {
            sendAppNotification({
              title: task.task_name || 'Task Stopped',
              message: 'Automation task was stopped.',
              type: 'warning',
            });
          }
        } else {
          const rawError = task.error || 'Operation failed';
          const firstLine = rawError.split('\n')[0];
          const isDailyLimit = (
            rawError.toLowerCase().includes("today’s easy apply limit") ||
            rawError.toLowerCase().includes("today's easy apply limit") ||
            rawError.toLowerCase().includes("daily_limit") ||
            rawError.toLowerCase().includes("continue applying tomorrow") ||
            rawError.toLowerCase().includes("limit easy apply submissions")
          );

          if (isDailyLimit) {
            subEl.textContent = "Reached today's Easy Apply limit (Paused until tomorrow)";
            if (typeof sendAppNotification === 'function') {
              sendAppNotification({
                title: "You reached today’s Easy Apply limit",
                message: "Great effort applying today. Easy Apply is paused until tomorrow to protect your account.",
                type: 'warning',
              });
            }
            if (typeof showSnackbar === 'function') {
              showSnackbar({
                title: "You reached today’s Easy Apply limit",
                message: "Great effort applying today. Automation paused until tomorrow to protect your account.",
                details: rawError,
                type: 'warn',
              });
            }
            if (typeof showDailyLimitModal === 'function') {
              showDailyLimitModal(rawError);
            }
          } else {
            subEl.textContent = `Failed: ${firstLine}`;

            if (typeof sendAppNotification === 'function') {
              sendAppNotification({
                title: task.task_name || 'Task Failed',
                message: firstLine,
                type: 'error',
              });
            }

            if (typeof showSnackbar === 'function') {
              showSnackbar({
                title: `Task Error: ${task.task_name || 'Automation'}`,
                message: firstLine,
                details: task.error,
                type: 'error',
              });
            }
            if (typeof showCenterAlert === 'function') {
              showCenterAlert(
                `Automation Stopped: ${task.task_name || 'Task'}`,
                task.error || 'The automation task encountered an issue and stopped.'
              );
            }
          }
        }
        if (typeof loadDashboardData === 'function') loadDashboardData();
        if (state.activeTab === 'tabEasyApply' && typeof fetchEasyApplyPosts === 'function') {
          fetchEasyApplyPosts();
        }
        if (typeof fetchHealth === 'function') fetchHealth();
      }

      if (hasQueuedItems) {
        card.classList.remove('hidden');
        subEl.textContent = `✓ ${task.task_name} finished. Next queued task starting...`;
        if (!state.pollingTimer) {
          state.pollingTimer = setInterval(pollTaskStatus, 1500);
        }
      } else {
        stopTaskPolling();
        const hideDelay = (task.status === 'error' || task.status === 'stopped') ? 7000 : (task.crawl_stats ? 3000 : 1500);
        setTimeout(() => {
          if (!state.pollingTimer) {
            card.classList.add('hidden');
            fetch('/api/tasks/clear', { method: 'POST' }).catch(() => {});
          }
        }, hideDelay);
      }
    } else {
      if (etaPill) etaPill.classList.add('hidden');
      const hasQueuedItems = (queue.length > 0);
      if (hasQueuedItems) {
        card.classList.remove('hidden');
        titleEl.textContent = 'Queue Active';
        subEl.textContent = `Waiting for next task to start (${queue.length} in queue)...`;
        if (!state.pollingTimer) {
          state.pollingTimer = setInterval(pollTaskStatus, 1500);
        }
      } else {
        card.classList.add('hidden');
        stopTaskPolling();
      }
    }
  } catch (err) {
    console.error('Task poll error:', err);
    stopTaskPolling();
  }
}

async function togglePauseActiveTask() {
  try {
    const statusRes = await fetch('/api/tasks/status');
    if (!statusRes.ok) return;
    const task = await statusRes.json();

    if (task.status === 'paused') {
      const res = await fetch('/api/tasks/resume', { method: 'POST' });
      const data = await res.json();
      if (res.ok && data.success) {
        showToast('▶️ Task resumed', 'success');
        pollTaskStatus();
      } else {
        showToast(data.message || 'Failed to resume task', 'warn');
      }
    } else if (task.status === 'running') {
      const res = await fetch('/api/tasks/pause', { method: 'POST' });
      const data = await res.json();
      if (res.ok && data.success) {
        showToast('⏸️ Task paused — you can run other tasks in parallel', 'info');
        pollTaskStatus();
      } else {
        showToast(data.message || 'No task is currently running to pause', 'warn');
      }
    }
  } catch (err) {
    showToast('Error toggling pause: ' + err.message, 'error');
  }
}

async function resumeTask(taskId) {
  try {
    const url = taskId ? `/api/tasks/resume?task_id=${encodeURIComponent(taskId)}` : '/api/tasks/resume';
    const res = await fetch(url, { method: 'POST' });
    const data = await res.json();
    if (res.ok && data.success) {
      showToast('▶️ Task resumed', 'success');
      pollTaskStatus();
    } else {
      showToast(data.message || 'Failed to resume task', 'warn');
    }
  } catch (err) {
    showToast('Error resuming task: ' + err.message, 'error');
  }
}

async function cancelPausedTask(taskId) {
  const confirmed = await showConfirm(
    'Cancel Paused Task',
    'Are you sure you want to discard this paused task? Its progress will be terminated.',
    { confirmText: 'Discard Task', danger: true }
  );
  if (!confirmed) return;
  try {
    const res = await fetch(`/api/tasks/paused/cancel/${encodeURIComponent(taskId)}`, { method: 'POST' });
    const data = await res.json();
    if (res.ok && data.success) {
      showToast('✓ Paused task cancelled', 'info');
      pollTaskStatus();
    } else {
      showToast(data.message || 'Failed to cancel paused task', 'warn');
    }
  } catch (err) {
    showToast('Error cancelling paused task: ' + err.message, 'error');
  }
}

async function cancelActiveTask() {
  const confirmed = await showConfirm(
    'Stop Ongoing Task',
    'Are you sure you want to stop the currently running automation task? Any in-flight progress will be cleanly halted.',
    { confirmText: 'Stop Task', danger: true }
  );
  if (!confirmed) return;
  try {
    const res = await fetch('/api/tasks/cancel', { method: 'POST' });
    const data = await res.json();
    if (res.ok && data.success) {
      showToast('✓ Task cancellation requested', 'info');
      pollTaskStatus();
    } else {
      showToast(data.message || 'No task is currently running', 'warn');
    }
  } catch (err) {
    showToast('Error stopping task: ' + err.message, 'error');
  }
}

async function cancelQueuedTask(taskId) {
  try {
    const res = await fetch(`/api/tasks/queue/cancel/${encodeURIComponent(taskId)}`, { method: 'POST' });
    const data = await res.json();
    if (res.ok) {
      showToast(data.message || 'Queued task cancelled', 'info');
      pollTaskStatus();
    } else {
      showToast(data.detail || 'Could not cancel task', 'error');
    }
  } catch (err) {
    showToast('Network error cancelling task: ' + err.message, 'error');
  }
}

async function clearTaskQueue() {
  try {
    const res = await fetch('/api/tasks/queue/clear', { method: 'POST' });
    const data = await res.json();
    if (res.ok) {
      showToast(data.message || 'Queue cleared', 'info');
      pollTaskStatus();
    } else {
      showToast(data.detail || 'Could not clear queue', 'error');
    }
  } catch (err) {
    showToast('Network error clearing queue: ' + err.message, 'error');
  }
}

function showCrawlSummaryModal(taskName, stats) {
  const modal = document.getElementById('crawlSummaryModal');
  const title = document.getElementById('crawlSummaryTitle');
  const grid = document.getElementById('crawlSummaryGrid');
  if (!modal || !grid) return;

  if (title) title.textContent = `${taskName || 'Crawler'} Summary`;

  const total = stats.total_crawled !== undefined ? stats.total_crawled : 0;
  const added = stats.newly_added !== undefined ? stats.newly_added : 0;
  const emailOutreach = stats.new_email_outreach !== undefined ? stats.new_email_outreach : 0;
  const draftPortal = stats.new_draft_portal !== undefined ? stats.new_draft_portal : 0;
  const skippedInDb = stats.skipped_already_added !== undefined ? stats.skipped_already_added : 0;
  const skippedOther = stats.skipped_other !== undefined ? stats.skipped_other : 0;
  const spamScam = stats.new_spam_scam !== undefined ? stats.new_spam_scam : 0;

  grid.innerHTML = `
    <div class="crawl-stat-card" style="border-left: 3px solid #38bdf8;">
      <div class="crawl-stat-val" style="color: #38bdf8;">${total}</div>
      <div class="crawl-stat-lbl">Total Posts Scanned</div>
    </div>
    <div class="crawl-stat-card" style="border-left: 3px solid #34d399;">
      <div class="crawl-stat-val" style="color: #34d399;">${added}</div>
      <div class="crawl-stat-lbl">Newly Added Jobs</div>
    </div>
    <div class="crawl-stat-card" style="border-left: 3px solid #818cf8;">
      <div class="crawl-stat-val" style="color: #818cf8;">${emailOutreach}</div>
      <div class="crawl-stat-lbl">Direct Email Outreach</div>
    </div>
    <div class="crawl-stat-card" style="border-left: 3px solid #f59e0b;">
      <div class="crawl-stat-val" style="color: #f59e0b;">${draftPortal}</div>
      <div class="crawl-stat-lbl">Drafts & Portals</div>
    </div>
    ${spamScam > 0 ? `
    <div class="crawl-stat-card" style="border-left: 3px solid #fda4af;">
      <div class="crawl-stat-val" style="color: #fda4af;">${spamScam}</div>
      <div class="crawl-stat-lbl">Spam / Scam Flagged</div>
    </div>` : ''}
    <div class="crawl-stat-card" style="border-left: 3px solid #94a3b8;">
      <div class="crawl-stat-val" style="color: #94a3b8;">${skippedInDb}</div>
      <div class="crawl-stat-lbl">Skipped (Already in DB)</div>
    </div>
    <div class="crawl-stat-card" style="border-left: 3px solid #f43f5e;">
      <div class="crawl-stat-val" style="color: #f43f5e;">${skippedOther}</div>
      <div class="crawl-stat-lbl">Skipped (No Match / Filtered)</div>
    </div>
  `;

  modal.classList.remove('hidden');
}

function closeCrawlSummaryModal() {
  const modal = document.getElementById('crawlSummaryModal');
  if (modal) modal.classList.add('hidden');
}

function initTaskLogsScrollListener() {
  const drawerEl = document.getElementById('taskLogsDrawer');
  if (drawerEl && !drawerEl.dataset.scrollBound) {
    drawerEl.dataset.scrollBound = 'true';
    drawerEl.addEventListener('scroll', () => {
      const distance = drawerEl.scrollHeight - drawerEl.scrollTop - drawerEl.clientHeight;
      state.logsUserScrolledUp = distance > 60;
    });
  }
}

function renderTaskLogs(logs) {
  const logsEl = document.getElementById('logsStream');
  const drawerEl = document.getElementById('taskLogsDrawer');
  if (!logsEl) return;

  initTaskLogsScrollListener();

  const logList = logs || [];
  const isAtBottom = drawerEl ? (drawerEl.scrollHeight - drawerEl.scrollTop - drawerEl.clientHeight <= 60) : true;

  // Truncate rendered DOM elements to the latest 200 lines to prevent DOM bloat & memory spikes
  const displayLogs = logList.length > 200 ? logList.slice(-200) : logList;
  logsEl.innerHTML = displayLogs.map((l) => `<div>${escapeHtml(l)}</div>`).join('');

  if (drawerEl && (isAtBottom || !state.logsUserScrolledUp)) {
    drawerEl.scrollTop = drawerEl.scrollHeight;
  }
  logsEl.scrollTop = logsEl.scrollHeight;
}

function toggleTaskLogs() {
  state.showLogs = !state.showLogs;
  const drawer = document.getElementById('taskLogsDrawer');
  if (drawer) {
    drawer.classList.toggle('hidden', !state.showLogs);
    if (state.showLogs) {
      state.logsUserScrolledUp = false;
      initTaskLogsScrollListener();
      drawer.scrollTop = drawer.scrollHeight;
      requestAnimationFrame(() => {
        drawer.scrollTop = drawer.scrollHeight;
      });
    }
  }
}

async function retryLastFailedTask() {
  if (!state.lastTaskLogId) {
    if (typeof showToast === 'function') {
      showToast('No recent task ID available to retry', 'warn');
    }
    return;
  }
  const retryBtn = document.getElementById('btnRetryActiveTask');
  if (retryBtn) retryBtn.classList.add('hidden');

  if (typeof reexecuteTask === 'function') {
    await reexecuteTask(state.lastTaskLogId);
  } else {
    try {
      if (typeof showToast === 'function') showToast('Retrying task...', 'info');
      const res = await fetch(`/api/tasks/reexecute/${encodeURIComponent(state.lastTaskLogId)}`, {
        method: 'POST'
      });
      const data = await res.json();
      if (res.ok && data.success) {
        if (typeof showToast === 'function') showToast(`✓ ${data.message || 'Task re-queued'}`, 'success');
        pollTaskStatus();
      } else {
        if (typeof showToast === 'function') showToast(data.detail || data.message || 'Failed to retry task', 'error');
      }
    } catch (err) {
      if (typeof showToast === 'function') showToast('Network error retrying task: ' + err.message, 'error');
    }
  }
}

async function changeConcurrencyMode(mode) {
  try {
    const res = await fetch('/api/tasks/concurrency', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode: mode }),
    });
    if (res.ok) {
      if (typeof showToast === 'function') {
        showToast(`⚡ Execution mode set to ${mode.toUpperCase()}`, 'success');
      }
      pollTaskStatus();
    }
  } catch (e) {
    console.error('Failed to change concurrency mode:', e);
  }
}

async function cancelSpecificActiveTask(taskId) {
  try {
    const res = await fetch(`/api/tasks/active/cancel/${encodeURIComponent(taskId)}`, {
      method: 'POST',
    });
    if (res.ok) {
      if (typeof showToast === 'function') {
        showToast('✓ Stopping parallel task...', 'info');
      }
      pollTaskStatus();
    }
  } catch (e) {
    console.error('Failed to cancel active task:', e);
  }
}

async function checkQueueRecovery() {
  try {
    const res = await fetch('/api/tasks/recovery-status');
    if (!res.ok) return;
    const data = await res.json();
    if (!data.has_recoverable || data.count === 0) return;

    const modal = document.getElementById('modalQueueRecovery');
    const countText = document.getElementById('recoveryTaskCountText');
    const listEl = document.getElementById('recoveryTasksList');
    if (!modal || !listEl) return;

    if (countText) {
      const extra = data.interrupted_count > 0 ? ` (including ${data.interrupted_count} interrupted mid-run)` : '';
      countText.textContent = `${data.count} task${data.count === 1 ? '' : 's'}${extra}`;
    }

    listEl.innerHTML = (data.tasks || []).map((t) => {
      const src = (t.metadata && t.metadata.source ? t.metadata.source.toLowerCase() : '');
      const lane = src.includes('indeed') ? 'indeed'
        : (t.type && (t.type.includes('chatgpt') || t.type.includes('gmail'))) ? 'ai'
        : 'linkedin';
      const badgeText = lane === 'indeed' ? 'Indeed' : (lane === 'ai' ? 'AI Outreach' : 'LinkedIn');
      const snippet = t.snippet || (t.metadata && t.metadata.location) || (t.metadata && t.metadata.query) || '';
      const interruptedBadge = t.interrupted
        ? '<span class="recovery-badge" style="background: rgba(244, 63, 94, 0.18); color: #fda4af; border: 1px solid rgba(244, 63, 94, 0.35); font-weight: 600;">⚡ Interrupted (Will Rerun)</span>'
        : '';
      return `
        <div class="recovery-task-item">
          <div class="recovery-task-info">
            <div class="recovery-task-title">${escapeHtml(t.name || 'Task')}</div>
            <div class="recovery-task-meta">
              ${interruptedBadge}
              <span class="recovery-badge ${lane}">${badgeText}</span>
              <span>${escapeHtml(snippet)}</span>
            </div>
          </div>
        </div>
      `;
    }).join('');

    modal.classList.remove('hidden');
  } catch (err) {
    console.error('Failed to check queue recovery status:', err);
  }
}

async function resumeRecoverableTasks() {
  const btn = document.getElementById('btnResumeRecovery');
  const label = document.getElementById('btnResumeRecoveryLabel');
  const discardBtn = document.getElementById('btnDiscardRecovery');

  if (btn) {
    if (btn.dataset.clicked === 'true') return;
    btn.dataset.clicked = 'true';
    btn.disabled = true;
    btn.style.pointerEvents = 'none';
    btn.style.opacity = '0.5';
    btn.style.cursor = 'not-allowed';
  }
  if (discardBtn) {
    discardBtn.disabled = true;
    discardBtn.style.pointerEvents = 'none';
  }
  if (label) label.textContent = 'Resuming...';

  try {
    const res = await fetch('/api/tasks/recovery/resume', { method: 'POST' });
    const data = await res.json();
    if (res.ok) {
      document.getElementById('modalQueueRecovery')?.classList.add('hidden');
      if (typeof showToast === 'function') {
        showToast(`✓ Resumed ${data.resumed_count || 'all'} task(s) into live queue`, 'success');
      }
      startTaskPolling();
    } else {
      if (typeof showToast === 'function') {
        showToast(data.detail || 'Failed to resume tasks', 'error');
      }
      // Re-enable in case of actual failure
      if (btn) {
        btn.dataset.clicked = 'false';
        btn.disabled = false;
        btn.style.pointerEvents = 'auto';
        btn.style.opacity = '1';
        btn.style.cursor = 'pointer';
      }
      if (discardBtn) {
        discardBtn.disabled = false;
        discardBtn.style.pointerEvents = 'auto';
      }
      if (label) label.textContent = 'Yes, Continue Tasks';
    }
  } catch (err) {
    if (typeof showToast === 'function') {
      showToast('Error resuming tasks: ' + err.message, 'error');
    }
    if (btn) {
      btn.dataset.clicked = 'false';
      btn.disabled = false;
      btn.style.pointerEvents = 'auto';
      btn.style.opacity = '1';
      btn.style.cursor = 'pointer';
    }
    if (discardBtn) {
      discardBtn.disabled = false;
      discardBtn.style.pointerEvents = 'auto';
    }
    if (label) label.textContent = 'Yes, Continue Tasks';
  }
}

async function discardRecoverableTasks() {
  const btn = document.getElementById('btnResumeRecovery');
  const discardBtn = document.getElementById('btnDiscardRecovery');
  if (discardBtn) {
    discardBtn.disabled = true;
    discardBtn.style.pointerEvents = 'none';
  }
  if (btn) {
    btn.disabled = true;
    btn.style.pointerEvents = 'none';
  }
  try {
    await fetch('/api/tasks/recovery/discard', { method: 'POST' });
  } catch (_) {}
  document.getElementById('modalQueueRecovery')?.classList.add('hidden');
  if (typeof showToast === 'function') {
    showToast('Preserved tasks discarded. Queue is clean.', 'info');
  }
}

// Global Bindings
window.startTaskPolling = startTaskPolling;
window.stopTaskPolling = stopTaskPolling;
window.pollTaskStatus = pollTaskStatus;
window.togglePauseActiveTask = togglePauseActiveTask;
window.resumeTask = resumeTask;
window.cancelPausedTask = cancelPausedTask;
window.cancelActiveTask = cancelActiveTask;
window.cancelSpecificActiveTask = cancelSpecificActiveTask;
window.changeConcurrencyMode = changeConcurrencyMode;
window.retryLastFailedTask = retryLastFailedTask;
window.cancelQueuedTask = cancelQueuedTask;
window.clearTaskQueue = clearTaskQueue;
window.showCrawlSummaryModal = showCrawlSummaryModal;
window.closeCrawlSummaryModal = closeCrawlSummaryModal;
window.renderTaskLogs = renderTaskLogs;
window.toggleTaskLogs = toggleTaskLogs;
window.toggleTaskDrawer = toggleTaskLogs;
window.checkQueueRecovery = checkQueueRecovery;
window.resumeRecoverableTasks = resumeRecoverableTasks;
window.discardRecoverableTasks = discardRecoverableTasks;
