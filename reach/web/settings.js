(() => {
  const st = { roles: [], selected: new Set() };

  async function loadSettings() {
    try {
      const [cfg, health] = await Promise.all([
        Reach.api("/api/v2/settings"),
        Reach.api("/api/v2/activity/health"),
      ]);
      document.getElementById("settingsResumePath").textContent = cfg.resume_path || "No resume configured";
      document.getElementById("cfgSearchQuery").value = cfg.search_query || "";
      document.getElementById("cfgSearchLocation").value = cfg.search_location || "";
      document.getElementById("cfgChatgptUrl").value = cfg.chatgpt_url || "";
      document.getElementById("cfgChatgptQuestionUrl").value = cfg.chatgpt_question_url || "";
      document.getElementById("cfgPacingMin").value = cfg.pacing_min_seconds ?? 4;
      document.getElementById("cfgPacingMax").value = cfg.pacing_max_seconds ?? 8;
      document.getElementById("cfgEasyCycles").value = cfg.easy_apply_cycles ?? 8;
      document.getElementById("cfgCrawlerCycles").value = cfg.crawler_cycles ?? 8;
      document.getElementById("cfgPollInterval").value = cfg.status_sync_interval ?? 3;
      document.getElementById("cfgHeadless").checked = Boolean(cfg.headless);

      const hb = document.getElementById("settingsHealthBadges");
      if (hb) {
        const items = [
          ["Database", health.database ? health.database.connected : health.db_ok !== false],
          ["LinkedIn", Boolean(health.linkedin?.connected)],
          ["Indeed", Boolean(health.indeed?.connected)],
          ["ChatGPT", Boolean(health.chatgpt?.connected)],
          ["Gmail", Boolean(health.gmail?.connected)],
        ];
        hb.innerHTML = items.map(([k, ok]) =>
          `<span class="badge ${ok ? "badge-sent" : "badge-dismissed"}">${Reach.esc(k)}: ${ok ? "OK" : "Check"}</span>`
        ).join("");
      }
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function loadDismissedRoles() {
    const search = document.getElementById("dismissedSearch")?.value.trim() || "";
    const orderBy = document.getElementById("dismissedSort")?.value || "name_asc";
    const qs = new URLSearchParams({ order_by: orderBy, limit: "500" });
    if (search) qs.set("search", search);
    try {
      const data = await Reach.api(`/api/v2/settings/dismissed-roles?${qs.toString()}`);
      st.roles = data.roles || data.items || [];
      document.getElementById("dismissedRolesCount").textContent = `${data.total ?? st.roles.length} blacklisted role(s)`;
      renderDismissedRoles();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  function renderDismissedRoles() {
    const tbody = document.getElementById("dismissedTableBody");
    if (!tbody) return;
    const rowsHtml = st.roles.length
      ? st.roles.map((r) => `
          <tr>
            <td><input type="checkbox" class="dr-cb" data-id="${Reach.esc(r.id)}" ${st.selected.has(r.id) ? "checked" : ""} aria-label="Select dismissed role" /></td>
            <td style="font-weight:600;">${Reach.esc(r.role_title || r.title)}</td>
            <td><span class="badge">${Reach.esc(r.source || "manual")}</span></td>
            <td>${r.occurrences ?? 1}</td>
            <td><button class="btn btn-sm btn-rose" onclick="ReachSettings.deleteRoles(['${Reach.esc(r.id)}'])">Delete</button></td>
          </tr>`).join("")
      : "";

    ReachUI.renderTableState(tbody, rowsHtml, 5, { title: "No dismissed roles found" });

    tbody.querySelectorAll(".dr-cb").forEach((cb) => {
      cb.addEventListener("change", (ev) => {
        const id = ev.target.dataset.id;
        ev.target.checked ? st.selected.add(id) : st.selected.delete(id);
      });
    });
  }

  async function login(service) {
    try {
      await Reach.api(`/api/v2/settings/login/${encodeURIComponent(service)}`, { method: "POST" });
      Reach.toast(`Launching headed browser login for ${service}`, "success");
      document.getElementById("taskDrawer").classList.add("open");
      Reach.refreshQueueDrawer();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function deleteRoles(ids) {
    if (!ids.length) return;
    try {
      await Reach.api("/api/v2/settings/dismissed-roles/delete", { method: "POST", body: JSON.stringify({ ids }) });
      st.selected.clear();
      Reach.toast(`Deleted ${ids.length} role(s)`, "success");
      loadDismissedRoles();
      Reach.refreshTopStrip();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  function wire() {
    document.getElementById("formUploadResume")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const file = document.getElementById("resumeFileInput").files[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      try {
        const res = await Reach.api("/api/v2/settings/resume", { method: "POST", body: fd });
        document.getElementById("settingsResumePath").textContent = res.resume_path;
        Reach.toast("Resume uploaded", "success");
      } catch (e) { Reach.toast(e.message, "error"); }
    });

    document.getElementById("formSettingsConfig")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const payload = {
        search_query: document.getElementById("cfgSearchQuery").value.trim(),
        search_location: document.getElementById("cfgSearchLocation").value.trim(),
        chatgpt_url: document.getElementById("cfgChatgptUrl").value.trim(),
        chatgpt_question_url: document.getElementById("cfgChatgptQuestionUrl").value.trim(),
        pacing_min_seconds: Number(document.getElementById("cfgPacingMin").value || 4),
        pacing_max_seconds: Number(document.getElementById("cfgPacingMax").value || 8),
        easy_apply_cycles: Number(document.getElementById("cfgEasyCycles").value || 8),
        crawler_cycles: Number(document.getElementById("cfgCrawlerCycles").value || 8),
        status_sync_interval: Number(document.getElementById("cfgPollInterval").value || 3),
        headless: document.getElementById("cfgHeadless").checked,
      };
      try {
        await Reach.api("/api/v2/settings", { method: "POST", body: JSON.stringify(payload) });
        Reach.toast("Settings saved", "success");
        Reach.refreshHealthAndSettings();
      } catch (e) { Reach.toast(e.message, "error"); }
    });

    document.getElementById("formAddDismissedRole")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const title = document.getElementById("newDismissedTitle").value.trim();
      const source = document.getElementById("newDismissedSource").value;
      try {
        await Reach.api("/api/v2/settings/dismissed-roles", { method: "POST", body: JSON.stringify({ title, source }) });
        document.getElementById("newDismissedTitle").value = "";
        loadDismissedRoles();
      } catch (e) { Reach.toast(e.message, "error"); }
    });

    let dt = null;
    document.getElementById("dismissedSearch")?.addEventListener("input", () => { clearTimeout(dt); dt = setTimeout(loadDismissedRoles, 260); });
    document.getElementById("dismissedSort")?.addEventListener("change", loadDismissedRoles);
    document.getElementById("btnDismissedSync")?.addEventListener("click", async () => {
      const res = await Reach.api("/api/v2/settings/dismissed-roles/sync", { method: "POST" });
      Reach.toast(`Synced ${res.added_count || 0} role(s)`, "success");
      loadDismissedRoles();
    });
    document.getElementById("btnDismissedDeleteBatch")?.addEventListener("click", () => {
      if (!st.selected.size) return Reach.toast("Select roles to delete", "error");
      deleteRoles([...st.selected]);
    });
    document.getElementById("dismissedSelectAll")?.addEventListener("change", (ev) => {
      st.roles.forEach((r) => ev.target.checked ? st.selected.add(r.id) : st.selected.delete(r.id));
      renderDismissedRoles();
    });

    Reach.registerTab("settings", () => { loadSettings(); loadDismissedRoles(); });
  }

  document.addEventListener("DOMContentLoaded", wire);
  window.ReachSettings = { login, deleteRoles };
})();
