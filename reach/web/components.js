/* ==========================================================================
   REACH V2 REUSABLE COMPONENT HELPERS (reach/web/components.js)
   Provides shared table rendering, empty states, semantic badges,
   custom accessible number steppers, and dynamic sticky offsets.
   ========================================================================== */

window.ReachUI = (() => {
  function esc(val) {
    return window.Reach ? window.Reach.esc(val) : String(val ?? "");
  }

  function badge(label, tone = "") {
    const cls = tone ? `badge badge-${esc(tone)}` : "badge";
    return `<span class="${cls}">${esc(label)}</span>`;
  }

  function emptyStateRow(colSpan, title, hint = "", actionHtml = "") {
    return `
      <tr>
        <td colspan="${Number(colSpan) || 1}" style="padding:0;border:0;">
          <div class="empty-state">
            <strong>${esc(title)}</strong>
            ${hint ? `<span>${esc(hint)}</span>` : ""}
            ${actionHtml ? `<div style="margin-top:4px;display:flex;gap:8px;flex-wrap:wrap;justify-content:center;">${actionHtml}</div>` : ""}
          </div>
        </td>
      </tr>`;
  }

  function stampTableCardLabels(table) {
    if (!table) return;
    const headers = [...table.querySelectorAll("thead th")].map((th) => th.textContent.trim());
    table.querySelectorAll("tbody tr").forEach((tr) => {
      const cells = [...tr.children];
      if (cells.length === 1 && cells[0].hasAttribute("colspan")) return;
      cells.forEach((td, i) => {
        const hdr = headers[i];
        if (!hdr) {
          td.setAttribute("data-label", "Select");
        } else if (!td.hasAttribute("data-label")) {
          td.setAttribute("data-label", hdr);
        }
      });
    });
  }

  function renderTableState(tbody, rowsHtml, colSpan, emptyOpts = {}) {
    if (!tbody) return;
    if (rowsHtml && rowsHtml.trim()) {
      tbody.innerHTML = rowsHtml;
    } else {
      tbody.innerHTML = emptyStateRow(
        colSpan,
        emptyOpts.title || "Nothing here yet",
        emptyOpts.hint || "",
        emptyOpts.actionHtml || ""
      );
    }
    stampTableCardLabels(tbody.closest("table"));
  }

  function _stepNumberInput(input, delta) {
    const stepRaw = parseFloat(input.step);
    const step = Number.isFinite(stepRaw) && stepRaw > 0 ? stepRaw : 1;
    const min = input.min !== "" && Number.isFinite(parseFloat(input.min)) ? parseFloat(input.min) : -Infinity;
    const max = input.max !== "" && Number.isFinite(parseFloat(input.max)) ? parseFloat(input.max) : Infinity;
    const currRaw = parseFloat(input.value);
    const base = Number.isFinite(currRaw)
      ? currRaw
      : (Number.isFinite(parseFloat(input.dataset.default)) ? parseFloat(input.dataset.default) : 0);

    let next = Math.min(max, Math.max(min, base + delta * step));
    const decimals = String(step).includes(".") ? String(step).split(".")[1].length : 0;
    next = Number(next.toFixed(decimals));
    input.value = String(next);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function enhanceSteppers(root = document) {
    root.querySelectorAll('input[type="number"]').forEach((input) => {
      if (input.closest(".num-stepper") || input.dataset.noStepper === "1") return;
      const wrapper = document.createElement("div");
      wrapper.className = "num-stepper";
      if (input.dataset.width) wrapper.style.minWidth = input.dataset.width;

      const labelText = input.dataset.label || "";
      if (labelText) {
        const lbl = document.createElement("span");
        lbl.className = "num-stepper-label";
        lbl.textContent = labelText;
        wrapper.appendChild(lbl);
      }

      const minus = document.createElement("button");
      minus.type = "button";
      minus.className = "num-stepper-btn";
      minus.textContent = "−";
      minus.setAttribute("aria-label", `Decrease ${labelText || input.id || "value"}`);
      minus.addEventListener("click", () => _stepNumberInput(input, -1));

      const plus = document.createElement("button");
      plus.type = "button";
      plus.className = "num-stepper-btn";
      plus.textContent = "+";
      plus.setAttribute("aria-label", `Increase ${labelText || input.id || "value"}`);
      plus.addEventListener("click", () => _stepNumberInput(input, 1));

      input.parentNode.insertBefore(wrapper, input);
      wrapper.appendChild(minus);
      wrapper.appendChild(input);
      wrapper.appendChild(plus);
    });
  }

  function syncStickyOffsets() {
    const header = document.querySelector(".top-strip");
    if (!header) return;
    const apply = () => {
      const h = Math.ceil(header.getBoundingClientRect().height);
      document.documentElement.style.setProperty("--top-strip-h", `${h}px`);
    };
    apply();
    if ("ResizeObserver" in window) {
      new ResizeObserver(apply).observe(header);
    }
    window.addEventListener("resize", apply);
  }

  return {
    badge,
    emptyStateRow,
    renderTableState,
    stampTableCardLabels,
    enhanceSteppers,
    syncStickyOffsets,
  };
})();
