(() => {
  const VALID_SUBS = new Set(["easy_apply", "questions", "indeed"]);
  function _initialSub() {
    const [hashTab, hashSub] = (window.location.hash || "").replace(/^#/, "").split("/");
    const saved = (hashTab === "apply" && VALID_SUBS.has(hashSub)) ? hashSub : localStorage.getItem("reach_v2_sub_apply");
    if (saved === "indeed" && !Reach.state.experimentalMode) return "easy_apply";
    return VALID_SUBS.has(saved) ? saved : "easy_apply";
  }

  const st = {
    sub: "easy_apply",
    easyStage: "new",
    indeedStage: "new",
    easyItems: [],
    easySelected: new Set(),
    indeedItems: [],
    indeedSelected: new Set(),
    qbItems: [],
    qbSelected: new Set(),
  };

  function switchSub(sub) {
    if (!VALID_SUBS.has(sub)) sub = "easy_apply";
    if (sub === "indeed" && !Reach.state.experimentalMode) sub = "easy_apply";
    st.sub = sub;
    Reach.setSubTabHash?.("apply", sub);
    document.querySelectorAll("#applySubTabs .sub-tab").forEach((b) => b.classList.toggle("active", b.dataset.sub === sub));
    document.querySelectorAll(".apply-subpanel").forEach((p) => p.classList.toggle("active", p.id === `sub-${sub}`));
    if (sub === "easy_apply") fetchEasy();
    else if (sub === "questions") fetchQuestions();
    else if (sub === "indeed") fetchIndeed();
  }

  async function checkRateLimit() {
    try {
      const r = await Reach.api("/api/v2/apply/rate-limit");
      const b = document.getElementById("applyRateLimitBanner");
      if (b) {
        b.style.display = r.is_paused ? "flex" : "none";
        if (r.is_paused) {
          document.getElementById("applyRateLimitReason").textContent = r.safeguard_reason || "LinkedIn safeguard pause active.";
        }
      }
    } catch {}
  }

  async function fetchEasy() {
    await checkRateLimit();
    try {
      const data = await Reach.api(`/api/v2/jobs?route=easy_apply&stage=${encodeURIComponent(st.easyStage)}&limit=100`);
      st.easyItems = data.items || [];
      renderEasy();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  function renderEasy() {
    const tbody = document.getElementById("easyTableBody");
    if (!tbody) return;
    const rowsHtml = st.easyItems.length
      ? st.easyItems.map((j) => `
          <tr>
            <td><input type="checkbox" class="easy-cb" data-id="${Reach.esc(j.id)}" ${st.easySelected.has(j.id) ? "checked" : ""} aria-label="Select Easy Apply job" /></td>
            <td>
              <div style="font-weight:600;">${Reach.esc(j.author_headline || "Role")}</div>
              <div style="font-size:12px;color:var(--text-dim);">${Reach.esc(j.author_name || "")}</div>
            </td>
            <td><span class="badge badge-${Reach.esc(j.stage)}">${Reach.esc(j.stage)}</span></td>
            <td style="font-size:12px;color:var(--text-dim);">${Reach.esc(j.location || "—")}</td>
            <td style="font-size:12px;color:var(--text-dim);max-width:240px;">${Reach.esc(j.rejection_reason || "—")}</td>
            <td style="white-space:nowrap;">
              <button class="btn btn-sm btn-primary" onclick="ReachApply.triggerEasy({ids:['${Reach.esc(j.id)}']})">Apply</button>
              <button class="btn btn-sm btn-rose" onclick="Reach.openDismissModal(['${Reach.esc(j.id)}'], ReachApply.reloadEasy)">Dismiss</button>
            </td>
          </tr>`).join("")
      : "";

    ReachUI.renderTableState(tbody, rowsHtml, 6, {
      title: `No Easy Apply jobs in "${st.easyStage}"`,
      hint: "Use Jobs crawl launcher (LinkedIn Easy Apply) or Bulk CSV Crawl to populate this queue.",
    });

    tbody.querySelectorAll(".easy-cb").forEach((cb) => {
      cb.addEventListener("change", (ev) => {
        const id = ev.target.dataset.id;
        ev.target.checked ? st.easySelected.add(id) : st.easySelected.delete(id);
      });
    });
  }

  async function triggerEasy(body) {
    const pacing = document.getElementById("easyPacingSelect")?.value || "safe";
    try {
      const res = await Reach.api("/api/v2/apply/easy-apply", {
        method: "POST",
        body: JSON.stringify({ ...body, pacing }),
      });
      st.easySelected.clear();
      Reach.toast(`Queued Easy Apply (${res.count || 1})`, "success");
      document.getElementById("taskDrawer").classList.add("open");
      Reach.refreshQueueDrawer();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function fetchQuestions() {
    const status = document.getElementById("qbFilterStatus")?.value || "ALL";
    const search = document.getElementById("qbSearch")?.value.trim() || "";
    const qs = new URLSearchParams();
    if (status && status !== "ALL") qs.set("status", status);
    if (search) qs.set("search", search);
    try {
      const data = await Reach.api(`/api/v2/apply/questions?${qs.toString()}`);
      st.qbItems = data.questions || [];
      const sumEl = document.getElementById("qbCountsSummary");
      if (sumEl) {
        sumEl.textContent = `Total: ${data.total_count ?? st.qbItems.length} • Answered: ${data.answered_count ?? 0} • Pending: ${data.pending_count ?? 0}`;
      }
      renderQuestions();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  function renderQuestions() {
    const tbody = document.getElementById("qbTableBody");
    if (!tbody) return;
    const rowsHtml = st.qbItems.length
      ? st.qbItems.map((q) => {
          const opts = (q.options || []).slice(0, 6).join(", ");
          return `
            <tr>
              <td><input type="checkbox" class="qb-cb" data-key="${Reach.esc(q.key)}" ${st.qbSelected.has(q.key) ? "checked" : ""} aria-label="Select question" /></td>
              <td>
                <div style="font-weight:600;">${Reach.esc(q.question)}</div>
                <div style="font-size:11px;color:var(--text-muted);">Seen ${q.occurrences || 1}x</div>
              </td>
              <td style="font-size:12px;color:var(--text-dim);">
                <div>${Reach.esc(q.category || "General")}</div>
                <div style="font-size:11px;color:var(--text-muted);">${Reach.esc(opts)}</div>
              </td>
              <td><span class="badge">${Reach.esc(q.status)}</span></td>
              <td>
                <input type="text" class="qb-ans-input" data-key="${Reach.esc(q.key)}" value="${Reach.esc(q.answer || "")}" placeholder="Enter answer..." style="width:100%;min-width:190px;" />
              </td>
            </tr>`;
        }).join("")
      : "";

    ReachUI.renderTableState(tbody, rowsHtml, 5, {
      title: "No screening questions in this filter",
      hint: "Switch Status to ALL to review saved answers, or add a custom question.",
    });

    tbody.querySelectorAll(".qb-cb").forEach((cb) => {
      cb.addEventListener("change", (ev) => {
        const k = ev.target.dataset.key;
        ev.target.checked ? st.qbSelected.add(k) : st.qbSelected.delete(k);
      });
    });
  }

  async function saveAllAnswers() {
    const answers = {};
    document.querySelectorAll(".qb-ans-input").forEach((inp) => {
      const val = inp.value.trim();
      if (val) answers[inp.dataset.key] = val;
    });
    if (!Object.keys(answers).length) return Reach.toast("No non-empty answers to save", "error");
    try {
      await Reach.api("/api/v2/apply/questions/answers", { method: "POST", body: JSON.stringify({ answers }) });
      Reach.toast("Saved screening answers", "success");
      fetchQuestions();
      Reach.refreshTopStrip();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function fetchIndeed() {
    try {
      const data = await Reach.api(`/api/v2/jobs?route=indeed_apply&stage=${encodeURIComponent(st.indeedStage)}&limit=100`);
      st.indeedItems = data.items || [];
      renderIndeed();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  function renderIndeed() {
    const tbody = document.getElementById("indeedTableBody");
    if (!tbody) return;
    const rowsHtml = st.indeedItems.length
      ? st.indeedItems.map((j) => `
          <tr>
            <td><input type="checkbox" class="indeed-cb" data-id="${Reach.esc(j.id)}" ${st.indeedSelected.has(j.id) ? "checked" : ""} aria-label="Select Indeed job" /></td>
            <td>
              <div style="font-weight:600;">${Reach.esc(j.author_headline || "Role")}</div>
              <div style="font-size:12px;color:var(--text-dim);">${Reach.esc(j.author_name || "")}</div>
            </td>
            <td><span class="badge badge-${Reach.esc(j.stage)}">${Reach.esc(j.stage)}</span></td>
            <td style="font-size:12px;color:var(--text-dim);">${Reach.esc((j.contact_emails || []).join(", ") || "—")}</td>
            <td style="white-space:nowrap;">
              <button class="btn btn-sm btn-primary" onclick="ReachApply.triggerIndeed({ids:['${Reach.esc(j.id)}']})">Apply</button>
              <button class="btn btn-sm btn-amber" onclick="ReachApply.draftIndeed('${Reach.esc(j.id)}')">Draft Pitch</button>
              <button class="btn btn-sm btn-rose" onclick="Reach.openDismissModal(['${Reach.esc(j.id)}'], ReachApply.reloadIndeed)">Dismiss</button>
            </td>
          </tr>`).join("")
      : "";

    ReachUI.renderTableState(tbody, rowsHtml, 5, {
      title: `No Indeed jobs in "${st.indeedStage}"`,
      hint: "Run Collect Indeed Jobs above to gather new Indeed listings.",
    });

    tbody.querySelectorAll(".indeed-cb").forEach((cb) => {
      cb.addEventListener("change", (ev) => {
        const id = ev.target.dataset.id;
        ev.target.checked ? st.indeedSelected.add(id) : st.indeedSelected.delete(id);
      });
    });
  }

  async function triggerIndeed(body) {
    try {
      const res = await Reach.api("/api/v2/apply/indeed", { method: "POST", body: JSON.stringify({ ...body, pacing: "safe" }) });
      st.indeedSelected.clear();
      Reach.toast(`Queued Indeed Apply (${res.count || 1})`, "success");
      document.getElementById("taskDrawer").classList.add("open");
      Reach.refreshQueueDrawer();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function draftIndeed(id) {
    try {
      await Reach.api("/api/v2/jobs/stage", { method: "POST", body: JSON.stringify({ ids: [id], stage: "drafted", route: "email" }) });
      await Reach.api("/api/v2/outreach/generate", { method: "POST", body: JSON.stringify({ ids: [id], force: true }) });
      Reach.toast("Moved to Outreach & queued draft", "success");
      Reach.refreshTopStrip();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  function wire() {
    document.querySelectorAll("#applySubTabs .sub-tab").forEach((b) => b.addEventListener("click", () => switchSub(b.dataset.sub)));
    const expChk = document.getElementById("chkExperimentalApply");
    if (expChk) {
      expChk.checked = Reach.state.experimentalMode;
      document.getElementById("btnSubTabIndeed").style.display = expChk.checked ? "inline-flex" : "none";
      expChk.addEventListener("change", () => {
        Reach.state.experimentalMode = expChk.checked;
        localStorage.setItem("reach_experimental", expChk.checked ? "1" : "0");
        document.getElementById("btnSubTabIndeed").style.display = expChk.checked ? "inline-flex" : "none";
        window.ReachJobs?.syncExperimental?.();
        if (!expChk.checked && st.sub === "indeed") switchSub("easy_apply");
      });
    }

    document.querySelectorAll("#easyStagePills .sub-tab").forEach((b) => b.addEventListener("click", () => {
      document.querySelectorAll("#easyStagePills .sub-tab").forEach((x) => x.classList.remove("active"));
      b.classList.add("active"); st.easyStage = b.dataset.stage; st.easySelected.clear(); fetchEasy();
    }));
    document.querySelectorAll("#indeedStagePills .sub-tab").forEach((b) => b.addEventListener("click", () => {
      document.querySelectorAll("#indeedStagePills .sub-tab").forEach((x) => x.classList.remove("active"));
      b.classList.add("active"); st.indeedStage = b.dataset.stage; st.indeedSelected.clear(); fetchIndeed();
    }));

    document.getElementById("btnApplyResumeSafeguard")?.addEventListener("click", async () => {
      await Reach.api("/api/v2/apply/rate-limit/resume", { method: "POST" });
      checkRateLimit();
      Reach.toast("Safeguard pause cleared", "success");
    });

    document.getElementById("btnEasyApplySelected")?.addEventListener("click", () => {
      if (!st.easySelected.size) return Reach.toast("Select Easy Apply jobs first", "error");
      triggerEasy({ ids: [...st.easySelected] });
    });
    document.getElementById("btnEasyApplyAllReady")?.addEventListener("click", () => triggerEasy({ all_ready: true }));
    document.getElementById("btnEasyRerunScreened")?.addEventListener("click", () => triggerEasy({ all_screened: true }));
    document.getElementById("easySelectAll")?.addEventListener("change", (ev) => {
      st.easyItems.forEach((j) => ev.target.checked ? st.easySelected.add(j.id) : st.easySelected.delete(j.id));
      renderEasy();
    });

    document.getElementById("btnEasyBulkCsv")?.addEventListener("click", () => document.getElementById("modalBulkCsv").classList.add("open"));
    document.getElementById("formBulkCsv")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const lines = document.getElementById("bulkCsvQueries").value.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean);
      const source = document.getElementById("bulkCsvSource").value;
      const location = document.getElementById("bulkCsvLocation").value.trim() || null;
      await Reach.api("/api/v2/jobs/crawl", {
        method: "POST",
        body: JSON.stringify({ source, location, items: lines.map((q) => ({ query: q })) }),
      });
      Reach.closeModal("modalBulkCsv");
      Reach.toast(`Queued ${lines.length} bulk crawl search(es)`, "success");
      document.getElementById("taskDrawer").classList.add("open");
      Reach.refreshQueueDrawer();
    });

    document.getElementById("qbFilterStatus")?.addEventListener("change", fetchQuestions);
    let qTimer = null;
    document.getElementById("qbSearch")?.addEventListener("input", () => { clearTimeout(qTimer); qTimer = setTimeout(fetchQuestions, 260); });
    document.getElementById("qbSelectAll")?.addEventListener("change", (ev) => {
      st.qbItems.forEach((q) => ev.target.checked ? st.qbSelected.add(q.key) : st.qbSelected.delete(q.key));
      renderQuestions();
    });
    document.getElementById("btnQbSaveAll")?.addEventListener("click", saveAllAnswers);
    document.getElementById("btnQbDeleteBatch")?.addEventListener("click", async () => {
      if (!st.qbSelected.size) return Reach.toast("Select questions first", "error");
      await Reach.api("/api/v2/apply/questions/delete", { method: "POST", body: JSON.stringify({ keys: [...st.qbSelected] }) });
      st.qbSelected.clear(); fetchQuestions(); Reach.refreshTopStrip();
    });
    document.getElementById("btnQbAnswerAi")?.addEventListener("click", async () => {
      const feed = document.getElementById("qbFeedFirst")?.checked || false;
      await Reach.api("/api/v2/apply/questions/answer", { method: "POST", body: JSON.stringify({ feed_then_answer: feed }) });
      Reach.toast("Queued AI Question Bank answering", "success");
      document.getElementById("taskDrawer").classList.add("open");
      Reach.refreshQueueDrawer();
    });
    document.getElementById("btnQbAddModal")?.addEventListener("click", () => document.getElementById("modalAddQuestion").classList.add("open"));
    document.getElementById("formAddQuestion")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      await Reach.api("/api/v2/apply/questions", {
        method: "POST",
        body: JSON.stringify({
          question: document.getElementById("addQbText").value.trim(),
          category: document.getElementById("addQbCategory").value.trim() || null,
          answer: document.getElementById("addQbAnswer").value.trim() || null,
        }),
      });
      Reach.closeModal("modalAddQuestion");
      document.getElementById("formAddQuestion").reset();
      fetchQuestions();
    });

    document.getElementById("indeedCrawlForm")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      await Reach.api("/api/v2/jobs/crawl", {
        method: "POST",
        body: JSON.stringify({
          source: "indeed",
          query: document.getElementById("indeedCrawlQuery").value.trim(),
          location: document.getElementById("indeedCrawlLocation").value.trim() || "India",
        }),
      });
      Reach.toast("Queued Indeed crawler", "success");
      document.getElementById("taskDrawer").classList.add("open");
      Reach.refreshQueueDrawer();
    });
    document.getElementById("btnIndeedApplySelected")?.addEventListener("click", () => {
      if (!st.indeedSelected.size) return Reach.toast("Select Indeed jobs first", "error");
      triggerIndeed({ ids: [...st.indeedSelected] });
    });
    document.getElementById("btnIndeedApplyAllReady")?.addEventListener("click", () => triggerIndeed({ all_ready: true }));
    document.getElementById("indeedSelectAll")?.addEventListener("change", (ev) => {
      st.indeedItems.forEach((j) => ev.target.checked ? st.indeedSelected.add(j.id) : st.indeedSelected.delete(j.id));
      renderIndeed();
    });

    st.sub = _initialSub();
    Reach.registerTab("apply", () => switchSub(st.sub));
    if (Reach.state.activeTab !== "apply") {
      document.querySelectorAll("#applySubTabs .sub-tab").forEach((b) => b.classList.toggle("active", b.dataset.sub === st.sub));
      document.querySelectorAll(".apply-subpanel").forEach((p) => p.classList.toggle("active", p.id === `sub-${st.sub}`));
    }
  }

  document.addEventListener("DOMContentLoaded", wire);
  window.ReachApply = {
    reloadEasy: fetchEasy,
    reloadIndeed: fetchIndeed,
    triggerEasy,
    triggerIndeed,
    draftIndeed,
    switchSub,
  };
})();
