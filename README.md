# AI Co-Design Event Poster Assistant

A conversational AI platform that helps non-designers create **accessible (WCAG 2.2 AA) event posters** through natural-language co-design.

This is a refactor and continuation of Harley Nemeth's BSc final-year project, *"Accessible Poster Generation Through Conversational AI Co-Design"* (NTU, 2026).

> **Status:** pre-development. The original deployment (Wix + Azure FastAPI + GitHub Models) is offline. The legacy code is preserved in `legacy/` for reference.

## Repository layout

| Path | Contents |
|---|---|
| `legacy/` | The FYP source exactly as submitted. Treat it as read-only reference. |
| `docs/PROJECT_CONTEXT.md` | What the project is, the original architecture, what worked and what failed. |
| `docs/LEGACY_AUDIT.md` | Root-cause analysis of every failed test plus other defects, with file:line references. |
| `docs/ROADMAP.md` | Proposed refactor plan and open decisions. |
| `docs/reference/` | Dissertation report (local only, git-ignored). |

## Next steps
See `docs/ROADMAP.md`, starting with Phase 0 decisions (dropping Wix, frontend stack, LLM provider).
