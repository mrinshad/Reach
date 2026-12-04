/* ==========================================================================
   REACH V2 CORE SHELL RUNTIME (reach/web/core.js)
   Handles /api/v2 client, 5-tab navigation, top-strip KPIs, task drawer,
   recovery dialog, shared dual-dismissal modal, WebAudio + sw.js notifications,
   and background-throttled polling.
   ========================================================================== */

window.Reach = (() => {
  const state = {
    activeTab: "jobs",
    pollIntervalMs: 3000,
    pollTimer: null,
    notifications: [],
    unreadCount: 0,
    headless: false,
    experimentalMode: localStorage.getItem("reach_experimental") === "1",
    lastTaskStatus: null,
    pendingDismissIds: [],
    pendingDismissCallback: null,
    tabHooks: {},
  };

  async function api(path, opts = {}) {
    const isForm = opts.body instanceof FormData;
    const headers = isForm ? (opts.headers || {}) : { "Content-Type": "application/json", ...(opts.headers || {}) };
    const resp = await fetch(path, { ...opts, headers });
    const text = await resp.text();
    let data = {};
    try { data = text ? JSON.parse(text) : {}; } catch { data = { raw: text }; }
    if (!resp.ok) {
      throw new Error(data.detail || data.message || `HTTP ${resp.status}`);
    }
    return data;
  }

  function esc(str) {
    return String(str ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  function toast(msg, type = "info") {
    const el = document.getElementById("snackbar");
    if (!el) return;
    el.textContent = msg;
    el.style.borderColor = type === "error" ? "var(--accent-rose)" : type === "success" ? "var(--accent-emerald)" : "var(--border-medium)";
    el.classList.add("open");
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.remove("open"), 3600);
  }

  function playChime() {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      const ctx = new Ctx();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(660, ctx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(880, ctx.currentTime + 0.12);
      gain.gain.setValueAtTime(0.06, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.25);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.26);
    } catch {}
  }

  function pushNotification(title, detail = "") {
    state.notifications.unshift({ title, detail, at: new Date().toLocaleTimeString() });
    if (state.notifications.length > 30) state.notifications.pop();
    state.unreadCount += 1;
    renderNotifications();
    playChime();
    if ("Notification" in window && Notification.permission === "granted" && navigator.serviceWorker?.controller) {
      try { navigator.serviceWorker.controller.postMessage({ type: "REACH_NOTIFY", title, body: detail }); } catch {}
    }
  }

  function renderNotifications() {
    const badge = document.getElementById("bellBadge");
    const list = document.getElementById("notifList");
    if (badge) {
      badge.textContent = state.unreadCount > 0 ? String(state.unreadCount) : "";
      badge.style.display = state.unreadCount > 0 ? "inline-flex" : "none";
    }
    if (list) {
      list.innerHTML = state.notifications.length
        ? state.notifications.map((n) => `<div class="notif-item"><strong>${esc(n.title)}</strong> <span style="color:var(--text-muted)">${esc(n.at)}</span><div>${esc(n.detail)}</div></div>`).join("")
        : `<div class="notif-item" style="color:var(--text-muted)">No notifications yet.</div>`;
    }
  }

  const VALID_TABS = new Set(["jobs", "outreach", "apply", "activity", "settings"]);

  function _readHashTarget() {
    const raw = (window.location.hash || "").replace(/^#/, "").trim();
    if (!raw) return { tab: null, sub: null };
    const [tab, sub] = raw.split("/");
    return { tab: VALID_TABS.has(tab) ? tab : null, sub: sub || null };
  }

  function _syncHash(tab, sub = null) {
    if (!VALID_TABS.has(tab)) return;
    const savedSub = sub || localStorage.getItem(`reach_v2_sub_${tab}`) || "";
    const targetHash = savedSub ? `#${tab}/${savedSub}` : `#${tab}`;
    if (window.location.hash !== targetHash) {
      try { window.history.replaceState(null, "", targetHash); } catch {}
    }
  }

  function switchTab(tab, opts = {}) {
    if (!VALID_TABS.has(tab)) return;
    state.activeTab = tab;
    localStorage.setItem("reach_v2_tab", tab);
    if (opts.syncHash !== false) _syncHash(tab, opts.sub || null);
    document.querySelectorAll(".nav-tab").forEach((b) => {
      const active = b.dataset.tab === tab;
      b.classList.toggle("active", active);
      if (active) b.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
    });
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
    const hook = state.tabHooks[tab];
    if (typeof hook === "function") hook();
  }

  function registerTab(tab, fn) {
    state.tabHooks[tab] = fn;
    if (state.activeTab === tab && typeof fn === "function") {
      fn();
    }
  }

  async function refreshTopStrip() {
    try {
      const s = await api("/api/v2/activity/stats");
      document.getElementById("kpiSentToday").textContent = String(s.sent_today ?? 0);
      document.getElementById("kpiDraftsReady").textContent = String(s.drafts_ready ?? 0);
      document.getElementById("kpiNeedsAnswers").textContent = String(s.needs_answers ?? 0);
      document.getElementById("kpiTasksQueued").textContent = String(s.tasks_queued ?? 0);
    } catch {}
  }

  async function refreshHealthAndSettings() {
    try {
      const [h, cfg] = await Promise.all([api("/api/v2/activity/health"), api("/api/v2/settings")]);
      const dot = document.getElementById("healthDot");
      const dbDown = h.database ? !h.database.connected : (h.db_ok === false);
      if (dot) dot.className = dbDown ? "dot err" : "dot ok";
      state.headless = Boolean(cfg.headless);
      updateHeadlessBtn();
      const sec = Number(cfg.status_sync_interval || 3);
      if (sec >= 1 && sec <= 30 && sec * 1000 !== state.pollIntervalMs) {
        state.pollIntervalMs = sec * 1000;
        restartPolling();
      }
    } catch {}
  }

  function updateHeadlessBtn() {
    const btn = document.getElementById("btnHeadlessToggle");
    if (!btn) return;
    btn.classList.toggle("is-active", state.headless);
    btn.textContent = state.headless ? "Headless: ON" : "Headless: OFF";
  }

  async function toggleHeadless() {
    try {
      const res = await api("/api/v2/settings/headless", {
        method: "POST",
        body: JSON.stringify({ headless: !state.headless }),
      });
      state.headless = Boolean(res.headless);
      updateHeadlessBtn();
      toast(`Browser mode: ${state.headless ? "Headless" : "Headed"}`, "success");
    } catch (e) {
      toast(e.message, "error");
    }
  }

  async function refreshQueueDrawer() {
    try {
      const q = await api("/api/v2/activity/queue");
      const active = (q.active_tasks && q.active_tasks[0]) || q.active_task || null;
      const queued = q.queue || [];
      const paused = (q.paused_tasks && q.paused_tasks[0]) || q.paused_task || null;

      const summary = document.getElementById("drawerSummary");
      if (summary) {
        if (active) summary.textContent = `Running: ${active.name || active.task_name} (${queued.length} queued)`;
        else if (paused) summary.textContent = `Paused: ${paused.name || paused.task_name}`;
        else if (queued.length) summary.textContent = `Queued: ${queued.length} task(s)`;
        else summary.textContent = "Queue idle";
      }

      if (state.lastTaskStatus === "running" && q.status !== "running") {
        pushNotification("Task Completed", active?.name || q.last_result || "Background task finished");
        refreshTopStrip();
      }
      state.lastTaskStatus = q.status;

      const controls = document.getElementById("drawerControls");
      if (controls) {
        controls.innerHTML = `
          ${active ? `<button class="btn btn-sm btn-amber" onclick="Reach.queuePause('${esc(active.id || '')}')">Pause</button>
                      <button class="btn btn-sm btn-rose" onclick="Reach.queueCancel('${esc(active.id || '')}','active')">Cancel</button>` : ""}
          ${paused ? `<button class="btn btn-sm btn-emerald" onclick="Reach.queueResume('${esc(paused.id || '')}')">Resume</button>
                      <button class="btn btn-sm btn-rose" onclick="Reach.queueCancel('${esc(paused.id || '')}','paused')">Cancel Paused</button>` : ""}
          ${queued.length ? `<button class="btn btn-sm" onclick="Reach.queueClear('pending')">Clear Pending</button>` : ""}
          <button class="btn btn-sm" onclick="Reach.queueClear('active')">Clear Active State</button>
        `;
      }

      const qList = document.getElementById("drawerQueueList");
      if (qList) {
        qList.innerHTML = queued.length
          ? queued.map((t, i) => `
              <div style="display:flex;justify-content:space-between;align-items:center;padding:4px 0;border-bottom:1px solid var(--border-subtle);font-size:12px;">
                <span>#${i + 1} ${esc(t.name || t.task_name || t.id)}</span>
                <button class="btn btn-sm btn-rose" onclick="Reach.queueCancel('${esc(t.id)}','queued')">Remove</button>
              </div>`).join("")
          : `<div style="font-size:12px;color:var(--text-muted);padding:4px 0;">No pending queued tasks.</div>`;
      }

      const logBox = document.getElementById("drawerLogs");
      if (logBox) {
        const lines = (q.logs || []).slice(-200);
        logBox.textContent = lines.length ? lines.join("\n") : "Waiting for task output...";
        logBox.scrollTop = logBox.scrollHeight;
      }
    } catch {}
  }

  async function queuePause(taskId) {
    await api("/api/v2/activity/queue/pause", { method: "POST", body: JSON.stringify({ task_id: taskId || null }) });
    refreshQueueDrawer();
  }
  async function queueResume(taskId) {
    await api("/api/v2/activity/queue/resume", { method: "POST", body: JSON.stringify({ task_id: taskId || null }) });
    refreshQueueDrawer();
  }
  async function queueCancel(taskId, scope) {
    await api("/api/v2/activity/queue/cancel", { method: "POST", body: JSON.stringify({ task_id: taskId || null, scope: scope || null }) });
    refreshQueueDrawer();
  }
  async function queueClear(scope) {
    await api("/api/v2/activity/queue/clear", { method: "POST", body: JSON.stringify({ scope }) });
    toast(`Cleared ${scope} tasks`, "success");
    refreshQueueDrawer();
    refreshTopStrip();
  }

  async function checkRecovery() {
    try {
      const r = await api("/api/v2/activity/recovery");
      if (r.has_recoverable && r.count > 0) {
        const list = document.getElementById("recoveryList");
        list.innerHTML = (r.tasks || []).map((t) => `<div class="notif-item"><span class="badge badge-drafted">⚡ Interrupted</span> <strong>${esc(t.task_name)}</strong></div>`).join("");
        document.getElementById("modalRecovery").classList.add("open");
      }
    } catch {}
  }

  async function resumeRecovery() {
    const btn = document.getElementById("btnRecoveryResume");
    if (btn && btn.disabled) return;
    if (btn) btn.disabled = true;
    try {
      const res = await api("/api/v2/activity/recovery/resume", { method: "POST" });
      document.getElementById("modalRecovery").classList.remove("open");
      toast(`Resumed ${res.resumed_count || 0} recovered task(s)`, "success");
      refreshQueueDrawer();
      document.getElementById("taskDrawer").classList.add("open");
    } catch (e) {
      toast(e.message, "error");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function discardRecovery() {
    try {
      await api("/api/v2/activity/recovery/discard", { method: "POST" });
      document.getElementById("modalRecovery").classList.remove("open");
      toast("Discarded preserved tasks");
    } catch (e) { toast(e.message, "error"); }
  }

  function openDismissModal(ids, onDone) {
    if (!ids || !ids.length) return;
    state.pendingDismissIds = [...ids];
    state.pendingDismissCallback = onDone || null;
    document.getElementById("dismissCountText").textContent = `${ids.length} job(s) selected`;
    document.getElementById("dismissReasonInput").value = "";
    document.getElementById("modalDismiss").classList.add("open");
  }

  async function submitDismiss(addToDismissedRoles) {
    const reason = document.getElementById("dismissReasonInput").value.trim() || null;
    try {
      await api("/api/v2/jobs/dismiss", {
        method: "POST",
        body: JSON.stringify({
          ids: state.pendingDismissIds,
          reason,
          add_to_dismissed_roles: Boolean(addToDismissedRoles),
        }),
      });
      document.getElementById("modalDismiss").classList.remove("open");
      toast(addToDismissedRoles ? "Dismissed & added role(s) to Dismissed Roles" : "Dismissed job(s)", "success");
      refreshTopStrip();
      if (typeof state.pendingDismissCallback === "function") state.pendingDismissCallback();
    } catch (e) {
      toast(e.message, "error");
    }
  }

  function closeModal(id) {
    const el = document.getElementById(id);
    if (el) el.classList.remove("open");
  }

  function registerServiceWorker() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
  }

  function restartPolling() {
    if (state.pollTimer) clearInterval(state.pollTimer);
    const interval = document.visibilityState === "hidden" ? Math.max(state.pollIntervalMs * 4, 15000) : state.pollIntervalMs;
    state.pollTimer = setInterval(() => {
      refreshTopStrip();
      refreshQueueDrawer();
    }, interval);
  }

  function init() {
    document.querySelectorAll(".nav-tab").forEach((b) => {
      b.addEventListener("click", () => switchTab(b.dataset.tab));
    });
    document.getElementById("btnHeadlessToggle")?.addEventListener("click", toggleHeadless);
    document.getElementById("btnBell")?.addEventListener("click", () => {
      const pop = document.getElementById("bellPopover");
      pop.classList.toggle("open");
      if (pop.classList.contains("open")) {
        state.unreadCount = 0;
        renderNotifications();
      }
    });
    document.getElementById("drawerHeader")?.addEventListener("click", () => {
      document.getElementById("taskDrawer").classList.toggle("open");
    });
    document.addEventListener("visibilitychange", restartPolling);

    window.ReachUI?.enhanceSteppers();
    window.ReachUI?.syncStickyOffsets();
    registerServiceWorker();
    renderNotifications();
    refreshTopStrip();
    refreshHealthAndSettings();
    refreshQueueDrawer();
    checkRecovery();
    restartPolling();

    window.addEventListener("hashchange", () => {
      const { tab } = _readHashTarget();
      if (tab && tab !== state.activeTab) switchTab(tab, { syncHash: false });
    });

    const hashTarget = _readHashTarget();
    const storedTab = localStorage.getItem("reach_v2_tab");
    const initialTab = hashTarget.tab || (VALID_TABS.has(storedTab) ? storedTab : "jobs");
    if (hashTarget.tab && hashTarget.sub) {
      localStorage.setItem(`reach_v2_sub_${hashTarget.tab}`, hashTarget.sub);
    }
    switchTab(initialTab);
  }

  return {
    state,
    api,
    esc,
    toast,
    switchTab,
    setSubTabHash: (tab, sub) => {
      if (sub) localStorage.setItem(`reach_v2_sub_${tab}`, sub);
      if (state.activeTab === tab) _syncHash(tab, sub);
    },
    registerTab,
    refreshTopStrip,
    refreshHealthAndSettings,
    refreshQueueDrawer,
    queuePause,
    queueResume,
    queueCancel,
    queueClear,
    resumeRecovery,
    discardRecovery,
    openDismissModal,
    submitDismiss,
    closeModal,
    pushNotification,
    init,
  };
})();

document.addEventListener("DOMContentLoaded", () => window.Reach.init());
