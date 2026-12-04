(() => {
  const st = { stage: "drafted", items: [], selected: new Set(), activeId: null };

  async function fetchOutreach() {
    const search = document.getElementById("outreachSearch")?.value.trim() || "";
    const qs = new URLSearchParams({
      stage: st.stage,
      route: "email",
      limit: "100",
      offset: "0",
    });
    if (search) qs.set("search", search);
    try {
      const data = await Reach.api(`/api/v2/jobs?${qs.toString()}`);
      st.items = data.items || [];
      renderTable();
      if (st.items.length) {
        const cur = st.items.find((x) => x.id === st.activeId) || st.items[0];
        openDrawer(cur);
      } else {
        document.getElementById("outreachDrawer").innerHTML = `<div style="color:var(--text-muted)">No outreach items in stage "${Reach.esc(st.stage)}".</div>`;
      }
    } catch (e) {
      Reach.toast(e.message, "error");
    }
  }

  function renderTable() {
    const tbody = document.getElementById("outreachTableBody");
    if (!tbody) return;
    const rowsHtml = st.items.length
      ? st.items.map((j) => {
          const checked = st.selected.has(j.id) ? "checked" : "";
          const activeStyle = j.id === st.activeId ? "background:var(--accent-primary-soft);" : "";
          const email = (j.contact_emails || [])[0] || "—";
          return `
            <tr data-id="${Reach.esc(j.id)}" style="${activeStyle}">
              <td><input type="checkbox" class="outreach-cb" data-id="${Reach.esc(j.id)}" ${checked} aria-label="Select outreach draft" /></td>
              <td class="outreach-open" style="cursor:pointer;">
                <div style="font-weight:600;">${Reach.esc(j.author_name || "Recruiter")}</div>
                <div style="font-size:12px;color:var(--text-dim);">${Reach.esc(j.author_headline || "")}</div>
              </td>
              <td style="font-size:12px;color:var(--text-dim);">${Reach.esc(email)}</td>
              <td><span class="badge badge-${Reach.esc(j.stage)}">${Reach.esc(j.stage)}</span></td>
              <td style="font-size:12px;color:var(--text-dim);max-width:220px;overflow:hidden;text-overflow:ellipsis;">${Reach.esc(j.generated_subject || "(No subject yet)")}</td>
            </tr>`;
        }).join("")
      : "";

    ReachUI.renderTableState(tbody, rowsHtml, 5, {
      title: `No items in "${st.stage}"`,
      hint: "Switch to Needs Draft to generate emails, or launch + Direct Outreach.",
    });

    tbody.querySelectorAll(".outreach-cb").forEach((cb) => {
      cb.addEventListener("change", (ev) => {
        const id = ev.target.dataset.id;
        if (ev.target.checked) st.selected.add(id); else st.selected.delete(id);
      });
    });
    tbody.querySelectorAll(".outreach-open").forEach((cell) => {
      cell.addEventListener("click", () => {
        const id = cell.closest("tr")?.dataset.id;
        const job = st.items.find((x) => x.id === id);
        if (job) {
          openDrawer(job);
          renderTable();
        }
      });
    });
  }

  function openDrawer(j) {
    st.activeId = j.id;
    const drawer = document.getElementById("outreachDrawer");
    if (!drawer) return;
    drawer.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:start;gap:8px;margin-bottom:8px;">
        <div>
          <h3 style="margin:0;font-size:15px;">${Reach.esc(j.author_name || "Recruiter")}</h3>
          <div style="font-size:12px;color:var(--text-dim);">${Reach.esc(j.author_headline || "")} &bull; ${Reach.esc((j.contact_emails || []).join(", ") || "No email")}</div>
        </div>
        <span class="badge badge-${Reach.esc(j.stage)}">${Reach.esc(j.stage)}</span>
      </div>
      <div class="outreach-jd-box">${Reach.esc(j.full_text || "")}</div>
      <div class="form-stack">
        <label>
          Subject
          <input type="text" id="draftSubjectInput" value="${Reach.esc(j.generated_subject || "")}" placeholder="Email subject..." />
        </label>
        <label>
          Body
          <textarea id="draftBodyInput" rows="10" placeholder="Generated email body...">${Reach.esc(j.generated_body || "")}</textarea>
        </label>
        <div class="toolbar" style="margin-bottom:0;">
          <button class="btn btn-sm btn-primary" type="button" onclick="ReachOutreach.generateOne('${Reach.esc(j.id)}', true)">Generate Mail from JD</button>
          <button class="btn btn-sm" type="button" onclick="ReachOutreach.cleanDraft()">Clean</button>
          <button class="btn btn-sm" type="button" onclick="ReachOutreach.saveDraft('${Reach.esc(j.id)}')">Save Edits</button>
          <button class="btn btn-sm btn-amber" type="button" onclick="ReachOutreach.openGmail('${Reach.esc(j.id)}')">Open in Gmail</button>
          <button class="btn btn-sm btn-emerald" type="button" onclick="ReachOutreach.sendIds(['${Reach.esc(j.id)}'])">Send Direct</button>
          <button class="btn btn-sm btn-rose" type="button" onclick="Reach.openDismissModal(['${Reach.esc(j.id)}'], ReachOutreach.reload)">Dismiss</button>
        </div>
      </div>
    `;
  }

  function cleanDraft() {
    const bodyEl = document.getElementById("draftBodyInput");
    const subjEl = document.getElementById("draftSubjectInput");
    if (!bodyEl) return;
    let text = bodyEl.value.replace(/```[a-zA-Z]*\n?/g, "").replace(/```/g, "").trim();
    const lines = text.split("\n");
    if (lines.length && /^subject\s*:/i.test(lines[0])) {
      const extracted = lines.shift().replace(/^subject\s*:\s*/i, "").trim();
      if (subjEl && !subjEl.value.trim() && extracted) subjEl.value = extracted;
      text = lines.join("\n").trim();
    }
    bodyEl.value = text;
    Reach.toast("Cleaned draft formatting", "success");
  }

  async function saveDraft(id) {
    const subj = document.getElementById("draftSubjectInput")?.value || "";
    const body = document.getElementById("draftBodyInput")?.value || "";
    try {
      await Reach.api(`/api/v2/jobs/${id}`, {
        method: "PUT",
        body: JSON.stringify({ generated_subject: subj, generated_body: body }),
      });
      Reach.toast("Draft saved", "success");
      fetchOutreach();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function generateOne(id, force = false) {
    try {
      await Reach.api("/api/v2/outreach/generate", { method: "POST", body: JSON.stringify({ ids: [id], force }) });
      Reach.toast("Queued ChatGPT email generation", "success");
      document.getElementById("taskDrawer").classList.add("open");
      Reach.refreshQueueDrawer();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function openGmail(id) {
    try {
      await Reach.api(`/api/v2/outreach/${id}/open-gmail`, { method: "POST" });
      Reach.toast("Queued Gmail compose window", "success");
      Reach.refreshQueueDrawer();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function sendIds(ids) {
    if (!ids.length) return;
    try {
      const pre = await Reach.api("/api/v2/outreach/preflight", { method: "POST", body: JSON.stringify({ ids }) });
      if ((pre.blocked || []).length && !(pre.allowed || []).length) {
        Reach.toast(`Blocked by ${pre.cooldown_days}-day recipient cooldown`, "error");
        return;
      }
      await Reach.api("/api/v2/outreach/send", { method: "POST", body: JSON.stringify({ ids }) });
      st.selected.clear();
      Reach.toast(`Queued Gmail dispatch (${ids.length})`, "success");
      document.getElementById("taskDrawer").classList.add("open");
      Reach.refreshQueueDrawer();
      Reach.refreshTopStrip();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  async function submitDirectOutreach(ev) {
    ev.preventDefault();
    const payload = {
      recipient_email: document.getElementById("directEmail").value.trim(),
      company_name: document.getElementById("directCompany").value.trim() || null,
      location: document.getElementById("directLocation").value.trim() || null,
      subject: document.getElementById("directSubject").value.trim() || null,
      body: document.getElementById("directBody").value.trim() || null,
      mode: document.getElementById("directMode").value,
    };
    try {
      await Reach.api("/api/v2/outreach/direct", { method: "POST", body: JSON.stringify(payload) });
      Reach.closeModal("modalDirectOutreach");
      document.getElementById("formDirectOutreach").reset();
      Reach.toast("Queued direct outreach", "success");
      fetchOutreach();
      Reach.refreshQueueDrawer();
    } catch (e) { Reach.toast(e.message, "error"); }
  }

  function wire() {
    document.querySelectorAll("#outreachStagePills .sub-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#outreachStagePills .sub-tab").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        st.stage = btn.dataset.stage;
        st.selected.clear();
        fetchOutreach();
      });
    });
    let t = null;
    document.getElementById("outreachSearch")?.addEventListener("input", () => {
      clearTimeout(t); t = setTimeout(fetchOutreach, 260);
    });
    document.getElementById("outreachSelectAll")?.addEventListener("change", (ev) => {
      st.items.forEach((j) => ev.target.checked ? st.selected.add(j.id) : st.selected.delete(j.id));
      renderTable();
    });
    document.getElementById("btnOutreachRefresh")?.addEventListener("click", fetchOutreach);
    document.getElementById("btnOutreachBatchGen")?.addEventListener("click", async () => {
      const ids = [...st.selected];
      if (!ids.length) return Reach.toast("Select rows first", "error");
      await Reach.api("/api/v2/outreach/generate", { method: "POST", body: JSON.stringify({ ids, force: false }) });
      Reach.toast(`Queued generation for ${ids.length} job(s)`, "success");
      st.selected.clear(); renderTable();
    });
    document.getElementById("btnOutreachBatchSend")?.addEventListener("click", () => {
      const ids = [...st.selected];
      if (!ids.length) return Reach.toast("Select rows first", "error");
      sendIds(ids);
    });
    document.getElementById("btnOutreachDirectModal")?.addEventListener("click", () => {
      document.getElementById("modalDirectOutreach").classList.add("open");
    });
    document.getElementById("formDirectOutreach")?.addEventListener("submit", submitDirectOutreach);

    Reach.registerTab("outreach", fetchOutreach);
  }

  document.addEventListener("DOMContentLoaded", wire);
  window.ReachOutreach = { reload: fetchOutreach, cleanDraft, saveDraft, generateOne, openGmail, sendIds };
})();
