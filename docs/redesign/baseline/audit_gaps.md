# Reach Baseline — Audit Gaps Resolution

This document records the definitive resolution of the three audit gaps identified prior to the rebuild, based on inspection of the codebase at tag `pre-redesign`.

---

## Gap 1: "Answer with AI" UI Button

### Investigation
- Scanned all HTML partials in `src/static/partials/`, client JavaScript files in `src/static/js/`, and CSS files.
- In `src/static/partials/tab_question_bank.html` and `src/static/js/question_bank.js`:
  - An `#btnQbankStatAi` filter pill exists, labeled `AI Suggested (0)`.
  - Individual question cards display an `🤖 AI Suggested` badge when their status is `AI_SUGGESTED`.
  - Action buttons exist to review AI-generated suggestions: `[ ✓ Approve ]` (`approveSingleAiSuggestedAnswer`) and `[ ✓ Approve All (N) ]` (`batchApproveAllAiSuggested`).
  - No button labeled "Answer with AI" exists in the UI to trigger automated ChatGPT generation.
- Automated answering is currently triggered only via CLI scripts:
  - `scripts/batch_answer_questions_via_chatgpt.py`
  - `scripts/sync_feed_and_answer_pending.py`
  - Both call `send_question_and_get_answer()` in `src/services/question_bank_service.py`.

### Conclusion & Rebuild Action
- **Does it exist in current UI?** No.
- **Rebuild Action**: In Stage 4 (Step 4.6) and Stage 6, a unified `question_bank.py` service will provide automated answering with ChatGPT (DB-first). A proper UI button will be added to the unified Apply tab / Question Bank, and the CLI command `reach answer-questions` will call this exact same function.

---

## Gap 2: `/api/notifications` Backend Endpoint

### Investigation
- Inspected `src/app.py` and all router files in `src/api/` (`posts.py`, `tasks.py`, `stats.py`, `settings.py`, `dismissed_roles.py`).
- Checked exported OpenAPI specification in `docs/redesign/baseline/openapi.json` (78 paths).
- Searched client-side code in `src/static/js/notifications.js`.

### Conclusion & Rebuild Action
- **Does `/api/notifications` exist?** No.
- **Code Reality**: Notifications are 100% client-side. `src/static/js/notifications.js` uses the browser's native HTML5 `Notification(title, options)` API and synthesizes audible chimes via the Web Audio API. Notifications trigger inside the client-side task drawer polling loop in `src/static/js/tasks.js` when queued tasks succeed or fail.
- **Rebuild Action**: In the simplified architecture, task notifications remain client-side toasts/chimes triggered by task state transitions; no unnecessary server-side notification queue endpoint is needed.

---

## Gap 3: `src/*.py` Re-export Shims

### Investigation
- Checked root package files in `src/`:
  - `src/__init__.py`: Aggregates and re-exports symbols from `src/services/` and `src/db/`.
  - `src/services/__init__.py`: Re-exports browser connectors, automation task managers, and domain services.
  - `src/db/__init__.py`: Re-exports database query helpers and models.
  - `src/config.py`: Acts as a shim/bridge synchronizing `config.json` with the `settings` database table.

### Conclusion & Rebuild Action
- **Do shims exist?** Yes.
- **Rebuild Action**: During the stage transitions (Stages 2–4), as code moves into the new `reach/` package structure (`reach/core/`, `reach/screening/`, `reach/sources/`, `reach/apply/`, `reach/outreach/`, `reach/track/`), the legacy files in `src/` will temporarily become one-line re-export shims pointing to the new modules. This guarantees that nothing breaks while migrating until the old `src/` is decommissioned in Stage 7.
