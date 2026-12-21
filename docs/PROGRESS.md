# Progress log

Newest entries first. Each entry gives the date, the milestone, what changed and why, and the evidence (tests, screenshots, live checks).

## 2026-12-21: M0 stabilisation
- **What:**
  - Renderer: a fixed A4 page scaled to fit, contrast enforced on every text pair, empty sections hidden, the tip timing fixed, and a higher-resolution export.
  - Backend: an LLM provider router (open-weight first) with quota cooldowns, per-client and global rate limits, a bounded PNG store, and `/health` listing the providers.
- **Why:** these were the assessment defects R1–R6, R8 and R9. Free-tier volatility had already broken the app twice (GitHub Models retired; Gemini allows 20 requests a day on some models).
- **Evidence:**
  - pytest: 33 passed (7 new router, cooldown, rate-limit and store tests).
  - `check_renderer.py`: 6 templates × 2 viewports all pass. The lowest contrast ratio is 4.86 (it was 1.26 before). There's no clipping, and the export is 2382×3369 px.
  - `run_e2e.py` against the stub LLM: no regressions. The only failures are the 3 known refine cases (TC-08, TC-09, TC-16), which are planned for M2.

## 2026-12-21: Evolution plan approved
- **What:** audit, market and technical research, and an evolution plan ([`EVOLUTION_PLAN.md`](EVOLUTION_PLAN.md)). [`ROADMAP.md`](ROADMAP.md) was rewritten as milestones M0–M6.
- **Why:** the project's direction moves from a dissertation prototype to a portfolio showcase and a production co-design tool for a commercial print studio. Zero-cost, open-weight-first.
- **Evidence:** the plan document, with sources cited.

## 2026-12-20: Prototype live and assessed
- **What:**
  - Wix replaced by a standalone chat UI.
  - GitHub Models (retired) replaced by Gemini with a model fallback chain.
  - Deployed to Render with CI-gated auto-deploy.
- **Evidence:**
  - 26 pytest tests.
  - 16/19 FYP browser test cases pass live, and all Appendix B API tests pass. See [`ASSESSMENT.md`](ASSESSMENT.md).
