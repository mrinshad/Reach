# Reach Project Documentation Agent Guide (`docs/`)

This directory contains high-level architecture designs, system workflow diagrams, account safety guidelines, and milestone tracking documentation for Reach.

---

## Documentation Directory Matrix

| Document | Description | Key Content Areas |
|---|---|---|
| [`TUTORIAL.md`](file:///Users/apple/Byten/linkedInScrapper/docs/TUTORIAL.md) | Complete user guide, interactive walkthrough & tutorials. | 5-minute setup, 5-tab workspace tour, and end-to-end user journeys. |
| [`FEATURES.md`](file:///Users/apple/Byten/linkedInScrapper/docs/FEATURES.md) | Authoritative reference of all system features & capabilities. | Queue engine, Easy Apply, Question Bank, Indeed Apply, dismissal safeguards, and outreach automation. |
| [`PRODUCT.md`](file:///Users/apple/Byten/linkedInScrapper/docs/PRODUCT.md) | High-level product vision, user audience, and core pillars. | Product mission, core feature pillars, target audience, and brand communication standards. |
| [`DESIGN.md`](file:///Users/apple/Byten/linkedInScrapper/docs/DESIGN.md) | Visual design tokens and component standards. | Dark palette variables, typography, radii, and accessibility guidelines. |
| [`ORCHESTRATION.md`](file:///Users/apple/Byten/linkedInScrapper/docs/ORCHESTRATION.md) | Agent workflow and governance rules. | Change tracking, discipline, and subagent inspection protocol. |
| [`redesign/`](file:///Users/apple/Byten/linkedInScrapper/docs/redesign/) | V2 Rebuild architecture plans, API v2 route map & progress log. | `REDESIGN_PLAN.md`, `IMPLEMENTATION_PLAN.md`, `route_map.md`, `retired_scripts.md`, `PROGRESS.md`. |
| [`adr/`](file:///Users/apple/Byten/linkedInScrapper/docs/adr/) | Architecture Decision Records. | ADR 0001 (Design System), ADR 0002 (Superseded), ADR 0003 (Simplified Pipeline Architecture). |

---

## Agent Directives for Documentation

1. **Accuracy with Codebase**: Whenever directories, endpoints, database fields, or UI partials change, keep [`AGENTS.md`](file:///Users/apple/Byten/linkedInScrapper/AGENTS.md), [`PROJECT_STATE.md`](file:///Users/apple/Byten/linkedInScrapper/PROJECT_STATE.md), [`CHANGELOG.md`](file:///Users/apple/Byten/linkedInScrapper/CHANGELOG.md), and [`README.md`](file:///Users/apple/Byten/linkedInScrapper/README.md) accurate.
2. **Apply Link Directives**: The user explicitly rolled back the apply link button. Do NOT document application link buttons as active UI components.
