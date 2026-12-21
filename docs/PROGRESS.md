# Progress log

Newest entries first. Each entry gives the date, the milestone, what changed and why, and the evidence (tests, screenshots, live checks).

## 2026-12-21: Conversation engine, redesign and document settings (M1/M2 bridge)
- **Why:** live probing of `v0.1-prototype` found logic errors in the phased conversation:
  - a generic first line became the title;
  - first-message details were dropped;
  - style requests were ignored;
  - "next Friday" was stored literally;
  - fields couldn't be removed.

  The user also asked for print settings that can be changed on the site (not only the design company's), a sleeker site and better templates.
- **What:**
  - The `/chat` single-turn engine, where the server validates and grounds everything ([ADR-002](adr/002-conversation-engine.md)).
  - A new UI and six rebuilt designs.
  - Page format, bleed, safe margin and DPI as user settings.
  - Print PDF with crop marks.
  - Text that shrinks to fit, so nothing clips.
- **Evidence:**
  - pytest: 59 passed.
  - **Conversation eval against real models (Groq gpt-oss / Qwen): 58/58 checks** across 20 scenarios. The first run scored 56/58; the prompt was then fixed for generic titles and for removing the button.
  - Stub browser E2E: 21/21, including TC-08, TC-09 and TC-16 (refine), which failed in v0.1. It now runs in CI.
  - Renderer check: 6 templates × 2 viewports, plus 3 extra formats × 6 templates, plus a long-content stress test on A5. Contrast passes everywhere with no overflow. The default export is 2551×3578 px (A4 + 3 mm bleed at 300 dpi).
- **Found along the way:**
  - Groq retired `qwen/qwen3-32b`, so it was replaced with `qwen/qwen3.8-27b`.
  - The local Cloudflare token is rejected (401), so the router now benches a provider on 401/403.

## 2026-12-21: M0 verified live → `v0.1-prototype` (commit f2f63f1)
- **Live E2E (real open-weight models via Groq):** 16/19 pass, including TC-10, which is fixed by the router failover. The only failures are the known refine cases (TC-08, TC-09, TC-16), planned for M2.
- **Live renderer check:** passes everything (6 templates × 2 viewports, empty states, a 2382×3369 export).
- **Follow-up:** `/health` now reports the deployed commit (`version`), so live checks can confirm the build.
- **Observation for M2:** dates are not normalised by the model ("14 March 2027"). The Design Document should store ISO dates and format them in the renderer.

## 2026-12-21: M0 live verification and the design company research
- **Live (commit 595c5a0):**
  - `/health` shows the chain groq, then cloudflare, then custom (Gemini). Groq answers in about 1.2 s.
  - `check_renderer.py` against production passes everything: 12 template/viewport checks, empty states, and the export at 2382×3369 px.
  - Live FYP E2E: 15/19 pass. The 3 known refine cases fail as expected. **TC-10 failed** with "busy or slow" (HTTP 502). A direct probe of the same request then succeeded every time with the correct CTA. The 502 came from the router treating a provider's invalid-JSON or JSON-mode 4xx reply as final.
- **Fix:**
  - The router now tries the next model on invalid JSON, a JSON-mode 400/422 or a 404.
  - On auth or unsupported-parameter errors it skips to the next provider.
  - pytest: 35 passed.
  - The live E2E now paces itself under the 15/minute per-client limit.
- **the design company:** public desk research is in local notes. Key finding: they accept **PDF only (300 dpi, 3 mm bleed, cut marks)**, so the PDF export (M3) is required for real use.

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
