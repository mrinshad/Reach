(() => {
  const PAGE_SIZE = 25;
  const st = { offset: 0, total: 0, items: [], selected: new Set(), activeJobId: null };

  function getFilters() {
    const expVal = document.getElementById("jobsFilterExp")?.value || "";
    const [minExp, maxExp] = expVal ? expVal.split("-") : [null, null];
    return {
      stage: document.getElementById("jobsFilterStage")?.value || "new",
      source: document.getElementById("jobsFilterSource")?.value || "all",
      route: document.getElementById("jobsFilterRoute")?.value || "all",
      location: document.getElementById("jobsFilterLocation")?.value || "all",
      reason: document.getElementById("jobsFilterReason")?.value || "all",
      search: document.getElementById("jobsSearchInput")?.value.trim() || "",
      min_exp: minExp,
      max_exp: maxExp,
    };
  }

  async function loadDropdowns() {
    try {
      const [locs, reasons] = await Promise.all([
        Reach.api("/api/v2/jobs/locations"),
        Reach.api("/api/v2/jobs/reasons"),
      ]);
      const locSel = document.getElementById("jobsFilterLocation");
      if (locSel) {
        const cur = locSel.value;
        locSel.innerHTML = `<option value="all">All Locations</option>` +
          (locs.locations || []).slice(0, 120).map((l) => `<option value="${Reach.esc(l)}">${Reach.esc(l)}</option>`).join("");
        if (cur) locSel.value = cur;
      }
      const rSel = document.getElementById("jobsFilterReason");
      if (rSel) {
        const cur = rSel.value;
        rSel.innerHTML = `<option value="all">All Reasons</option>` +
          (reasons.reasons || []).slice(0, 80).map((r) => `<option value="${Reach.esc(r)}">${Reach.esc(r)}</option>`).join("");
        if (cur) rSel.value = cur;
      }
    } catch {}
  }

  async function fetchJobs() {
    const f = getFilters();
    const qs = new URLSearchParams({
      stage: f.stage,
      source: f.source,
      route: f.route,
      location: f.location,
      reason: f.reason,
      limit: String(PAGE_SIZE),
      offset: String(st.offset),
    });
    if (f.search) qs.set("search", f.search);
    if (f.min_exp !== null) qs.set("min_exp", f.min_exp);
    if (f.max_exp !== null) qs.set("max_exp", f.max_exp);

    try {
      const data = await Reach.api(`/api/v2/jobs?${qs.toString()}`);
      st.items = data.items || [];
      st.total = Number(data.total || 0);
      renderTable();
      if (st.items.length && !st.items.some((x) => x.id === st.activeJobId)) {
        selectDetail(st.items[0]);
      } else if (!st.items.length) {
        document.getElementById("jobsDetailPane").innerHTML = `<div style="color:var(--text-muted)">No jobs match current filters.</div>`;
      }
    } catch (e) {
      Reach.toast(e.message, "error");
    }
  }

  function updateBatchBar() {
    const bar = document.getElementById("jobsBatchBar");
    const cnt = st.selected.size;
    if (bar) bar.style.display = cnt > 0 ? "flex" : "none";
    const lbl = document.getElementById("jobsSelCount");
    if (lbl) lbl.textContent = `${cnt} selected`;
  }

  function renderTable() {
    const tbody = document.getElementById("jobsTableBody");
    if (!tbody) return;
    const rowsHtml = st.items.length
      ? st.items.map((j) => {
          const checked = st.selected.has(j.id) ? "checked" : "";
          const emails = (j.contact_emails || []).slice(0, 2).join(", ") || "—";
          const expStr = j.raw_experience || (j.min_experience != null ? `${j.min_experience}y` : "—");
          return `
            <tr data-id="${Reach.esc(j.id)}">
              <td><input type="checkbox" class="job-row-cb" data-id="${Reach.esc(j.id)}" ${checked} aria-label="Select job" /></td>
              <td class="job-open-cell" style="cursor:pointer;">
                <div style="font-weight:600;">${Reach.esc(j.author_headline || "Role")}</div>
                <div style="font-size:12px;color:var(--text-dim);">${Reach.esc(j.author_name || "Unknown")}</div>
              </td>
              <td>
                <span class="badge">${Reach.esc(j.source || "web")}</span>
                <span class="badge">${Reach.esc(j.route || "email")}</span>
              </td>
              <td><span class="badge badge-${Reach.esc(j.stage)}">${Reach.esc(j.stage)}</span></td>
              <td style="font-size:12px;">
                <div>${Reach.esc(expStr)}</div>
                <div style="color:var(--text-dim);">${Reach.esc(j.location || "—")}</div>
              </td>
              <td style="font-size:12px;color:var(--text-dim);max-width:180px;overflow:hidden;text-overflow:ellipsis;">${Reach.esc(emails)}</td>
              <td style="white-space:nowrap;">
                <button class="btn btn-sm btn-primary" onclick="ReachJobs.generateOne('${Reach.esc(j.id)}')">Gen Mail</button>
                <button class="btn btn-sm btn-rose" onclick="Reach.openDismissModal(['${Reach.esc(j.id)}'], ReachJobs.reload)">Dismiss</button>
              </td>
            </tr>`;
        }).join("")
      : "";

    ReachUI.renderTableState(tbody, rowsHtml, 7, {
      title: "No jobs match your filters",
      hint: "Try resetting stage/source filters or run a crawl above.",
      actionHtml: `<button class="btn btn-sm" onclick="document.getElementById('btnJobsReset')?.click()">Reset Filters</button>`,
    });

    tbody.querySelectorAll(".job-row-cb").forEach((cb) => {
      cb.addEventListener("change", (ev) => {
        const id = ev.target.dataset.id;
        if (ev.target.checked) st.selected.add(id); else st.selected.delete(id);
        updateBatchBar();
      });
    });
    tbody.querySelectorAll(".job-open-cell").forEach((cell) => {
      cell.addEventListener("click", () => {
        const id = cell.closest("tr")?.dataset.id;
        const job = st.items.find((x) => x.id === id);
        if (job) selectDetail(job);
      });
    });

    const pageStart = st.total ? st.offset + 1 : 0;
    const pageEnd = Math.min(st.offset + st.items.length, st.total);
    document.getElementById("jobsPageInfo").textContent = `Showing ${pageStart}–${pageEnd} of ${st.total}`;
    document.getElementById("btnJobsPrev").disabled = st.offset <= 0;
    document.getElementById("btnJobsNext").disabled = st.offset + PAGE_SIZE >= st.total;
    updateBatchBar();
  }

  function selectDetail(j) {
    st.activeJobId = j.id;
    const pane = document.getElementById("jobsDetailPane");
    if (!pane) return;
    const emails = (j.contact_emails || []).join(", ") || "None";
    const phones = (j.contact_phones || []).join(", ") || "None";
    const applyBtn = j.route === "easy_apply"
      ? `<button class="btn btn-sm btn-emerald" onclick="ReachJobs.applyOne('${Reach.esc(j.id)}','easy-apply')">Easy Apply</button>`
      : j.route === "indeed_apply"
      ? `<button class="btn btn-sm btn-emerald" onclick="ReachJobs.applyOne('${Reach.esc(j.id)}','indeed')">Indeed Apply</button>`
      : "";

    pane.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:start;gap:8px;margin-bottom:8px;">
        <div>
          <h3 style="margin:0;font-size:15px;">${Reach.esc(j.author_headline || "Role")}</h3>
          <div style="font-size:12px;color:var(--text-dim);">${Reach.esc(j.author_name || "")} &bull; ${Reach.esc(j.location || "Location N/A")}</div>
        </div>
        <span class="badge badge-${Reach.esc(j.stage)}">${Reach.esc(j.stage)}</span>
      </div>
      <div style="font-size:12px;margin-bottom:10px;color:var(--text-dim);">
        <div><strong>Emails:</strong> ${Reach.esc(emails)}</div>
        <div><strong>Phones:</strong> ${Reach.esc(phones)}</div>
        ${j.rejection_reason ? `<div><strong>Note:</strong> ${Reach.esc(j.rejection_reason)}</div>` : ""}
      </div>
      <div class="toolbar" style="margin-bottom:10px;">
        <button class="btn btn-sm btn-primary" onclick="ReachJobs.generateOne('${Reach.esc(j.id)}')">Generate Mail</button>
        ${applyBtn}
        <button class="btn btn-sm btn-amber" onclick="ReachJobs.markSpam(['${Reach.esc(j.id)}'])">Spam</button>
        <button class="btn btn-sm btn-rose" onclick="Reach.openDismissModal(['${Reach.esc(j.id)}'], ReachJobs.reload)">Dismiss</button>
      </div>
      <div class="jobs-jd-text">${Reach.esc(j.full_text || "")}</div>
    `;
  }

  async function launchCrawl(ev) {
    ev.preventDefault();
    const source = document.getElementById("crawlSource").value;
    const rawQuery = document.getElementById("crawlQuery").value.trim();
    const location = document.getElementById("crawlLocation").value.trim() || null;
    const timeFilter = document.getElementById("crawlTimeFilter").value;
    const cycles = document.getElementById("crawlCycles").value ? Number(document.getElementById("crawlCycles").value) : null;
    const maxJobs = document.getElementById("crawlMaxJobs").value ? Number(document.getElementById("crawlMaxJobs").value) : null;

    const queries = rawQuery.includes(",") ? rawQuery.split(",").map((s) => s.trim()).filter(Boolean) : [rawQuery || null];
    const payload = {
      source,
      location,
      time_filter: timeFilter,
      cycles,
      max_jobs: maxJobs,
      items: queries.map((q) => ({ query: q })),
    };
    try {
      const res = await Reach.api("/api/v2/jobs/crawl", { method: "POST", body: JSON.stringify(payload) });
      Reach.toast(`Queued ${res.count || 1} crawl task(s) for ${source}`, "success");
      document.getElementById("taskDrawer").classList.add("open");
      Reach.refreshQueueDrawer();
      Reach.refreshTopStrip();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function submitManualJd(ev) {
    ev.preventDefault();
    const payload = {
      author_name: document.getElementById("addJdCompany").value.trim(),
      author_headline: document.getElementById("addJdTitle").value.trim(),
      email: document.getElementById("addJdEmail").value.trim() || null,
      location: document.getElementById("addJdLocation").value.trim() || null,
      post_url: document.getElementById("addJdUrl").value.trim() || null,
      full_text: document.getElementById("addJdText").value.trim(),
    };
    try {
      await Reach.api("/api/v2/jobs/manual", { method: "POST", body: JSON.stringify(payload) });
      Reach.closeModal("modalAddJd");
      document.getElementById("formAddJd").reset();
      Reach.toast("Manual job added", "success");
      fetchJobs();
      Reach.refreshTopStrip();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function generateOne(id) {
    try {
      await Reach.api("/api/v2/outreach/generate", { method: "POST", body: JSON.stringify({ ids: [id] }) });
      Reach.toast("Queued ChatGPT draft generation", "success");
      Reach.refreshQueueDrawer();
      Reach.refreshTopStrip();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function applyOne(id, platform) {
    try {
      await Reach.api(`/api/v2/apply/${platform}`, { method: "POST", body: JSON.stringify({ ids: [id], pacing: "safe" }) });
      Reach.toast(`Queued ${platform} application`, "success");
      Reach.refreshQueueDrawer();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function markSpam(ids) {
    try {
      await Reach.api("/api/v2/jobs/spam", { method: "POST", body: JSON.stringify({ ids, reason: "Scam" }) });
      st.selected.clear();
      Reach.toast("Marked as spam", "success");
      fetchJobs();
      Reach.refreshTopStrip();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  function wire() {
    document.getElementById("jobsCrawlForm")?.addEventListener("submit", launchCrawl);
    document.getElementById("formAddJd")?.addEventListener("submit", submitManualJd);
    document.getElementById("btnJobsOpenAddJd")?.addEventListener("click", () => {
      document.getElementById("modalAddJd").classList.add("open");
    });
    document.getElementById("btnJobsRefresh")?.addEventListener("click", () => { fetchJobs(); loadDropdowns(); });
    ["jobsFilterStage", "jobsFilterSource", "jobsFilterRoute", "jobsFilterExp", "jobsFilterLocation", "jobsFilterReason"].forEach((id) => {
      document.getElementById(id)?.addEventListener("change", () => { st.offset = 0; fetchJobs(); });
    });
    let searchTimer = null;
    document.getElementById("jobsSearchInput")?.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { st.offset = 0; fetchJobs(); }, 280);
    });
    document.getElementById("btnJobsReset")?.addEventListener("click", () => {
      document.getElementById("jobsFilterStage").value = "new";
      document.getElementById("jobsFilterSource").value = "all";
      document.getElementById("jobsFilterRoute").value = "all";
      document.getElementById("jobsFilterExp").value = "";
      document.getElementById("jobsFilterLocation").value = "all";
      document.getElementById("jobsFilterReason").value = "all";
      document.getElementById("jobsSearchInput").value = "";
      st.offset = 0;
      fetchJobs();
    });
    document.getElementById("btnJobsPrev")?.addEventListener("click", () => { st.offset = Math.max(0, st.offset - PAGE_SIZE); fetchJobs(); });
    document.getElementById("btnJobsNext")?.addEventListener("click", () => { st.offset += PAGE_SIZE; fetchJobs(); });
    document.getElementById("jobsSelectAll")?.addEventListener("change", (ev) => {
      st.items.forEach((j) => ev.target.checked ? st.selected.add(j.id) : st.selected.delete(j.id));
      renderTable();
    });
    document.getElementById("btnJobsBatchGen")?.addEventListener("click", async () => {
      await Reach.api("/api/v2/outreach/generate", { method: "POST", body: JSON.stringify({ ids: [...st.selected] }) });
      Reach.toast(`Queued draft generation for ${st.selected.size} job(s)`, "success");
      st.selected.clear(); renderTable();
    });
    document.getElementById("btnJobsBatchToOutreach")?.addEventListener("click", async () => {
      await Reach.api("/api/v2/jobs/stage", { method: "POST", body: JSON.stringify({ ids: [...st.selected], stage: "drafted", route: "email" }) });
      st.selected.clear(); fetchJobs(); Reach.refreshTopStrip();
    });
    document.getElementById("btnJobsBatchSpam")?.addEventListener("click", () => markSpam([...st.selected]));
    document.getElementById("btnJobsBatchDismiss")?.addEventListener("click", () => {
      Reach.openDismissModal([...st.selected], () => { st.selected.clear(); fetchJobs(); });
    });

    function syncExperimental() {
      const sel = document.getElementById("crawlSource");
      const opt = sel?.querySelector("option[value='indeed']");
      const enabled = Boolean(Reach.state.experimentalMode);
      if (opt) {
        opt.hidden = !enabled;
        opt.disabled = !enabled;
      }
      if (!enabled && sel && sel.value === "indeed") sel.value = "linkedin_posts";
    }

    syncExperimental();
    Reach.registerTab("jobs", () => { syncExperimental(); loadDropdowns(); fetchJobs(); });
  }

  document.addEventListener("DOMContentLoaded", wire);
  window.ReachJobs = { reload: fetchJobs, generateOne, applyOne, markSpam, syncExperimental: () => {
    const sel = document.getElementById("crawlSource");
    const opt = sel?.querySelector("option[value='indeed']");
    const enabled = Boolean(Reach.state.experimentalMode);
    if (opt) {
      opt.hidden = !enabled;
      opt.disabled = !enabled;
    }
    if (!enabled && sel && sel.value === "indeed") sel.value = "linkedin_posts";
  } };
})();
