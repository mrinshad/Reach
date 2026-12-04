(() => {
  const VALID_SUBS = new Set(["logs", "jobs_history", "analytics"]);
  function _initialSub() {
    const [hashTab, hashSub] = (window.location.hash || "").replace(/^#/, "").split("/");
    const saved = (hashTab === "activity" && VALID_SUBS.has(hashSub)) ? hashSub : localStorage.getItem("reach_v2_sub_activity");
    return VALID_SUBS.has(saved) ? saved : "logs";
  }

  const st = {
    sub: "logs",
    logs: [],
    selectedLogs: new Set(),
    histJobs: [],
    selectedJobs: new Set(),
  };

  function switchSub(sub) {
    if (!VALID_SUBS.has(sub)) sub = "logs";
    st.sub = sub;
    Reach.setSubTabHash?.("activity", sub);
    document.querySelectorAll("#activitySubTabs .sub-tab").forEach((b) => b.classList.toggle("active", b.dataset.sub === sub));
    document.querySelectorAll(".act-subpanel").forEach((p) => p.classList.toggle("active", p.id === `sub-${sub}`));
    if (sub === "logs") fetchLogs();
    else if (sub === "jobs_history") fetchJobHistory();
    else if (sub === "analytics") fetchAnalytics();
  }

  async function fetchLogs() {
    const status = document.getElementById("actLogStatusFilter")?.value || "ALL";
    const qs = new URLSearchParams({ limit: "60" });
    if (status && status !== "ALL") qs.set("status", status);
    try {
      const [data, counts] = await Promise.all([
        Reach.api(`/api/v2/activity/logs?${qs.toString()}`),
        Reach.api("/api/v2/activity/logs/counts"),
      ]);
      st.logs = data.runs || data.logs || data.items || [];
      const sumEl = document.getElementById("actLogCountsSummary");
      if (sumEl) sumEl.textContent = `Total: ${counts.all ?? counts.total ?? st.logs.length}`;
      renderLogs();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  function renderLogs() {
    const tbody = document.getElementById("actLogsBody");
    if (!tbody) return;
    const rowsHtml = st.logs.length
      ? st.logs.map((r) => `
          <tr>
            <td><input type="checkbox" class="act-log-cb" data-id="${Reach.esc(r.id)}" ${st.selectedLogs.has(r.id) ? "checked" : ""} aria-label="Select run log" /></td>
            <td>
              <div style="font-weight:600;">${Reach.esc(r.task_name || r.task_type)}</div>
              <div style="font-size:11px;color:var(--text-muted);font-family:var(--font-mono);">${Reach.esc(r.id)}</div>
            </td>
            <td><span class="badge">${Reach.esc(r.status)}</span></td>
            <td style="font-size:12px;color:var(--text-dim);">${Reach.esc((r.started_at || r.created_at || "").slice(0, 19).replace("T", " "))}</td>
            <td style="font-size:12px;color:var(--text-dim);max-width:260px;">${Reach.esc(r.result_summary || "—")}</td>
            <td style="white-space:nowrap;">
              <button class="btn btn-sm" onclick="ReachActivity.viewLog('${Reach.esc(r.id)}')">Logs</button>
              <button class="btn btn-sm btn-amber" onclick="ReachActivity.retryLogs(['${Reach.esc(r.id)}'])">Retry</button>
            </td>
          </tr>`).join("")
      : "";

    ReachUI.renderTableState(tbody, rowsHtml, 6, { title: "No run logs found" });

    tbody.querySelectorAll(".act-log-cb").forEach((cb) => {
      cb.addEventListener("change", (ev) => {
        const id = ev.target.dataset.id;
        ev.target.checked ? st.selectedLogs.add(id) : st.selectedLogs.delete(id);
      });
    });
  }

  async function viewLog(id) {
    try {
      const r = await Reach.api(`/api/v2/activity/logs/${id}`);
      document.getElementById("modalRunLogTitle").textContent = r.task_name || id;
      const lines = Array.isArray(r.logs) ? r.logs : [];
      document.getElementById("modalRunLogBody").textContent = lines.length ? lines.join("\n") : (r.result_summary || "No logs captured.");
      document.getElementById("modalRunLog").classList.add("open");
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function retryLogs(ids) {
    if (!ids.length) return;
    try {
      await Reach.api("/api/v2/activity/logs/retry", { method: "POST", body: JSON.stringify({ ids }) });
      st.selectedLogs.clear();
      Reach.toast(`Re-queued ${ids.length} run(s)`, "success");
      document.getElementById("taskDrawer").classList.add("open");
      Reach.refreshQueueDrawer();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function fetchJobHistory() {
    const stage = document.getElementById("actJobStageFilter")?.value || "history";
    const search = document.getElementById("actJobSearch")?.value.trim() || "";
    const qs = new URLSearchParams({ stage, limit: "100", order_by: "updated_desc" });
    if (search) qs.set("search", search);
    try {
      const data = await Reach.api(`/api/v2/jobs?${qs.toString()}`);
      st.histJobs = data.items || [];
      renderJobHistory();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  function renderJobHistory() {
    const tbody = document.getElementById("actJobsBody");
    if (!tbody) return;
    const rowsHtml = st.histJobs.length
      ? st.histJobs.map((j) => `
          <tr>
            <td><input type="checkbox" class="act-job-cb" data-id="${Reach.esc(j.id)}" ${st.selectedJobs.has(j.id) ? "checked" : ""} aria-label="Select history job" /></td>
            <td>
              <div style="font-weight:600;">${Reach.esc(j.author_headline || "Role")}</div>
              <div style="font-size:12px;color:var(--text-dim);">${Reach.esc(j.author_name || "")}</div>
            </td>
            <td>
              <span class="badge badge-${Reach.esc(j.stage)}">${Reach.esc(j.stage)}</span>
              <span class="badge">${Reach.esc(j.route || "—")}</span>
            </td>
            <td style="font-size:12px;color:var(--text-dim);max-width:280px;">${Reach.esc(j.rejection_reason || "—")}</td>
            <td>
              <button class="btn btn-sm btn-emerald" onclick="ReachActivity.restoreJobs(['${Reach.esc(j.id)}'])">Restore</button>
            </td>
          </tr>`).join("")
      : "";

    ReachUI.renderTableState(tbody, rowsHtml, 5, { title: "No job history rows found" });

    tbody.querySelectorAll(".act-job-cb").forEach((cb) => {
      cb.addEventListener("change", (ev) => {
        const id = ev.target.dataset.id;
        ev.target.checked ? st.selectedJobs.add(id) : st.selectedJobs.delete(id);
      });
    });
  }

  async function restoreJobs(ids) {
    if (!ids.length) return;
    try {
      await Reach.api("/api/v2/jobs/revert", { method: "POST", body: JSON.stringify({ ids }) });
      st.selectedJobs.clear();
      Reach.toast(`Restored ${ids.length} job(s) to prior active stage`, "success");
      fetchJobHistory();
      Reach.refreshTopStrip();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function fetchAnalytics() {
    const days = document.getElementById("analyticsDays")?.value || "30";
    try {
      const [a, stats] = await Promise.all([
        Reach.api(`/api/v2/activity/analytics?days=${encodeURIComponent(days)}`),
        Reach.api("/api/v2/activity/stats"),
      ]);
      const sc = stats.stage_counts || {};
      const grid = document.getElementById("analyticsKpiGrid");
      if (grid) {
        const cards = [
          ["Total Jobs", stats.total_posts ?? 0],
          ["Sent (Email)", sc.sent ?? 0],
          ["Applied (Portal)", sc.applied ?? 0],
          ["Drafted Ready", sc.drafted ?? 0],
          ["Needs Answers", sc.needs_answers ?? 0],
          ["Dismissed", sc.dismissed ?? 0],
        ];
        grid.innerHTML = cards.map(([l, v]) => `<div class="metric-box"><div class="val">${v}</div><div class="lbl">${Reach.esc(l)}</div></div>`).join("");
      }

      const chart = document.getElementById("analyticsChart");
      const series = a.timeline_applied || a.timeline_scraped || a.daily_series || a.daily_applied || a.daily_activity || [];
      if (chart) {
        if (!series.length) {
          chart.innerHTML = `<div style="color:var(--text-muted);font-size:13px;">No time-series points in selected range.</div>`;
        } else {
          const maxVal = Math.max(1, ...series.map((d) => Number(d.count ?? d.sent ?? d.applied ?? d.total ?? 0)));
          chart.innerHTML = series.slice(-24).map((d) => {
            const val = Number(d.count ?? d.sent ?? d.applied ?? d.total ?? 0);
            const h = Math.max(4, Math.round((val / maxVal) * 140));
            const lbl = d.label || String(d.date || d.day || "").slice(5);
            return `<div class="bar-col" title="${Reach.esc(d.date || lbl)}: ${val}"><span style="font-size:10px;color:var(--text-dim)">${val}</span><div class="bar-fill" style="height:${h}px"></div><span class="bar-lbl">${Reach.esc(lbl)}</span></div>`;
          }).join("");
          chart.scrollLeft = chart.scrollWidth;
        }
      }
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  function wire() {
    document.querySelectorAll("#activitySubTabs .sub-tab").forEach((b) => b.addEventListener("click", () => switchSub(b.dataset.sub)));
    document.getElementById("btnActivityRefresh")?.addEventListener("click", () => switchSub(st.sub));
    document.getElementById("actLogStatusFilter")?.addEventListener("change", fetchLogs);
    document.getElementById("actLogSelectAll")?.addEventListener("change", (ev) => {
      st.logs.forEach((r) => ev.target.checked ? st.selectedLogs.add(r.id) : st.selectedLogs.delete(r.id));
      renderLogs();
    });
    document.getElementById("btnActRetrySelected")?.addEventListener("click", () => {
      if (!st.selectedLogs.size) return Reach.toast("Select log rows first", "error");
      retryLogs([...st.selectedLogs]);
    });
    document.getElementById("btnActDeleteSelected")?.addEventListener("click", async () => {
      if (!st.selectedLogs.size) return Reach.toast("Select log rows first", "error");
      await Reach.api("/api/v2/activity/logs/delete", { method: "POST", body: JSON.stringify({ ids: [...st.selectedLogs] }) });
      st.selectedLogs.clear(); fetchLogs();
    });
    document.getElementById("btnActClearAllLogs")?.addEventListener("click", async () => {
      await Reach.api("/api/v2/activity/logs/delete", { method: "POST", body: JSON.stringify({ clear_all: true }) });
      st.selectedLogs.clear(); fetchLogs(); Reach.toast("Cleared all logs", "success");
    });

    document.getElementById("actJobStageFilter")?.addEventListener("change", fetchJobHistory);
    let jt = null;
    document.getElementById("actJobSearch")?.addEventListener("input", () => { clearTimeout(jt); jt = setTimeout(fetchJobHistory, 260); });
    document.getElementById("actJobSelectAll")?.addEventListener("change", (ev) => {
      st.histJobs.forEach((j) => ev.target.checked ? st.selectedJobs.add(j.id) : st.selectedJobs.delete(j.id));
      renderJobHistory();
    });
    document.getElementById("btnActRestoreSelected")?.addEventListener("click", () => {
      if (!st.selectedJobs.size) return Reach.toast("Select jobs to restore", "error");
      restoreJobs([...st.selectedJobs]);
    });
    document.getElementById("analyticsDays")?.addEventListener("change", fetchAnalytics);

    st.sub = _initialSub();
    Reach.registerTab("activity", () => switchSub(st.sub));
  }

  document.addEventListener("DOMContentLoaded", wire);
  window.ReachActivity = { viewLog, retryLogs, restoreJobs };
})();
