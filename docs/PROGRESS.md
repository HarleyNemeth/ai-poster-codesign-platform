# Progress log

Newest entries first. Each entry gives the date, the milestone, what changed and why, and the evidence (tests, screenshots, live checks).

## 2026-12-21: Public release review
- **External review** of the public repository: no secrets in files or history, all tests green, live app loads. Findings acted on:
  - **Image proxy hardened.** The SSRF check resolved the host, then the HTTP client resolved it again, leaving a DNS-rebinding window. A custom network backend now validates and connects to the same address in one step, keeping TLS hostname checks. The proxy also served any `image/*`, including SVG, which can carry script, from the app's own origin. It now serves only PNG, JPEG, GIF or WebP, confirmed by file signature, with `nosniff` and a sandboxing CSP. The body is streamed with a hard 5 MB cap.
  - **Tests:** 4 new tests (rebinding, SVG/HTML rejection, safe headers, size cap), giving 110. A real HTTPS image still loads; `127.0.0.1` is refused.
  - **README:** screenshots added (`docs/images/`, produced by `tests/e2e/make_screenshots.py` against the live site), and a "How it was built" section stating the dissertation's status and how an AI coding agent was used in the refactor.
  - **Notes tidied:** `EVOLUTION_PLAN.md` is marked as the pre-refactor plan, with its open questions brought up to date, and the logs no longer refer to "the user".
  - **History:** the partner studio's name and the student number are removed from all commits, and commit emails moved to the GitHub no-reply address.

## 2026-12-21: Public release preparation (639294d + cleanup)
- **Live re-check:** the co-design suite with the real model scored **20/20** after the selection-colour fix (CD-02b now passes: "Coloured the venue #c0392b").
- **Cleanup:**
  - Removed `/generate`, `/store-png` and `/dl`, the FYP-era endpoints with no callers, along with their prompts and about 300 lines. The router and rate-limit tests were ported to `/chat`, giving 106 unit tests.
  - pyflakes is clean.
  - The partner-studio research note moved to local-only storage.
  - Emoji and dingbats removed from the UI and docs.
- **README:** rewritten as a structured portfolio document, with every figure taken from test logs.
- **Evidence:** all five browser suites pass against the stub: renderer and designs show no failures, E2E 21/21, co-design 20/20, print 11/11.

## 2026-12-21: Import v2 and the print pipeline verified live (6bb1915)
- **Live results:**
  - `check_print.py`: **11/11**. An A5 CMYK PDF/X-4 is built in 7.5 s on Render free (0.5 s locally). Fonts are fetched from Google Fonts and embedded, and every word can be extracted.
  - `check_renderer.py` and `check_designs.py`: no failures.
  - FYP browser E2E with the real model: **21/21**.
  - Co-design suite with the real model: **19/20**. Import rebuild took 19.8 s, including the first model downloads, and every field and the plate/object were extracted.
  - Conversation eval: **88/89**.
- **Bug found and fixed:** "make this red" with the venue selected recoloured the venue only 1 time in 3 on the live model. The other two times it switched the whole palette (Terracotta).
  - Colour requests on a selection ("make/turn this red", named colours or hex) are now applied in code as an element op, with no model call.
  - The prompt now says such requests never change the palette.
  - Covered by a unit test, and CD-02b now records the reply and the element.
- **Eval check updated:** the one eval miss was the model choosing the new **Retro** preset for a jazz night. The check predated the catalogue and only allowed the four FYP templates, so it now accepts any suitable poster preset. The rerun passed 7/7.

## 2026-12-21: Import v2 and the print pipeline (M5/M3)
- **Why:** testing with Gemini-made designs showed the rebuild missing display/script text and leaving blurred, ghosted backgrounds. Rebuilding imported designs is the feature the user values most. M3 (print-ready output) was next on the plan.
- **Import v2** ([ADR-004 amendment](adr/004-reference-image-import.md)):
  - **Detection:** PP-OCRv5 text detection with per-line reading.
  - **Masks:** glyph and glow masks.
  - **Cleanup:** surface-aware, with exact fills plus MI-GAN.
  - **Elements:** plates rebuilt as elements (filled/rounded text, circle stickers as rotated badges); lettering pictures with retype.
  - **Grouping:** date lines kept separate.
  - The original is kept for comparison.
- **Import evidence:** `tests/e2e/import_bench.py` on 4 synthetic AI-style designs with ground-truth clean backgrounds. v1 → v2:

  | Design | Recall | err_text |
  |---|---|---|
  | Sunset | 0.77 → **1.00** | 76 → **3** |
  | Festival | 0.78 → **1.00** | 62 → **5** |
  | Neon script | 0.73 → 0.93 | 81 → 23 |
  | Menu | 1.00 | 2 (unchanged) |

  - Text residue in the cleaned plate fell to **0** on 3 of 4 designs.
  - The remaining weakness is neon glow on texture.
- **Print pipeline** ([ADR-005](adr/005-print-pipeline.md)):
  - The browser sends per-word text runs plus an art layer with the text knocked out.
  - The server (ReportLab + pikepdf) sets vector text with embedded Google Fonts. It produces FOGRA39 CMYK with K-only black, registration crop marks and PDF/X-4 identification, or RGB.
  - Preflight checks bleed, DPI, text size, trim and safe zone, real-background contrast and ink coverage. It's also available in chat ("is it ready to print?").
  - The raster PDF is kept as a fallback.
- **Pipeline evidence:**
  - pytest **116 passed**, including 12 print tests.
  - `check_print.py` **11/11**. An A5 CMYK PDF takes 0.5 s locally. It has a FOGRA39 OutputIntent, Trim 148×210 + 3 mm bleed, CMYK art, all fonts embedded and every word extractable.
  - Effects text stays raster as designed. The fallback works.
- **Regressions:** `run_codesign.py` 20/20, `run_e2e.py` 21/21, `check_designs.py` and `check_renderer.py` no failures (local stub).
- **Found on the way:**
  - html2canvas sets the second line of tight headings slightly too low, so vector text now matches the editor better than the old PDF.
  - ReportLab silently references unembedded Helvetica, so the canvas now starts on embedded Vera.

## 2026-12-21: M1 verified live (19e1cea)
- **Deploy:** CI passed for 19e1cea but Render didn't auto-deploy (757c25c had been skipped for failing CI: TC-13 was flaky). Deployed manually from the Render dashboard; `/health` reports `19e1cea`.
- **Live results:**
  - Renderer check: pass. Export 2551×3578.
  - `check_designs.py`: no failures.
  - FYP browser E2E with the real model: **21/21**.
  - Co-design suite with the real model: **19/20**. CD-02b expected the stub's exact red, but the live model picked another red (#d93838). The assertion now accepts any clear red.
  - **Import rebuild on live took 12.5 s** (cold Tesseract download from the CDN), and every field was read correctly.
  - Conversation eval: **88/89**. The miss was a generic first line taken as the title once ("Pottery Workshop"); 3/3 reruns pass, so it's model variance.

## 2026-12-21: Design catalogue, AI-controlled tools, menus and image import (M1/M2/M5)
- **Why:** user feedback on the live 27ab288 build:
  - the title could only be resized, not moved or centred;
  - there were too few templates, colours and layouts;
  - menus were needed as well as posters;
  - reference images should be importable as editable elements;
  - design-tool features should be driven by the assistant rather than toolbars.
- **Research:** designers use AI heavily but keep final control (AI in Design Report 2026). Tesseract.js only reads light-on-dark display type after greyscale and contrast preprocessing (measured; see ADR-004).
- **What:**
  - A design catalogue with 16 presets, 12 layouts, 20 palettes and 20 type pairings ([ADR-003](adr/003-design-document-and-catalogue.md)).
  - Typed, validated element / add / remove / menu / background operations, with locks and grounding.
  - Menus with leaders, tags and a legend.
  - Direct manipulation: select, drag, inline edit, nudge, undo/redo.
  - Browser image import: rebuild, background, picture, logo ([ADR-004](adr/004-reference-image-import.md)).
  - Quick commands (undo/redo/help) answered without a model call.
- **Evidence:**
  - **Live check of 27ab288 before starting:** renderer pass, E2E 21/21, eval 58/58.
  - pytest: 100 passed (40 new design-operation tests, plus a quick-command test).
  - `check_designs.py`: 37/37 cases. Every preset as poster and menu on A4 and a 3×1 m banner, plus placement, effects, image-background and shape cases. Contrast passes everywhere with no spill. A contact sheet was reviewed by eye.
  - `run_codesign.py` (stub, CI): 20/20.
    - Title moved and centred by chat; click-select then "make this bigger" / "make this red"; drag stored as an offset.
    - Undo/redo through the buttons and by asking; inline text edit; badge, QR and palette; help; a menu from chat.
    - **Import rebuild of a reference poster in 1.6–3.4 s:** title, date/time, venue, button link and plate colour read correctly, and the red circle cut out as its own element. Then use as background, IndexedDB persistence across reload, and a 394 KB print PDF.
  - FYP browser E2E: still 21/21.
  - **Real-model eval (Groq gpt-oss / Qwen, Gemini fallback):** 19 new scenarios (element operations, selection, badge/QR, palette/preset/font by name, gradient, lock, menu build/edit/no invented prices, help, undo, import intents), 31/31 checks.
    - The first full run was 87/89. A copy request was refused and a "which templates?" question was routed to help; both prompt rules were fixed.
    - A second full run hit Groq tokens-per-minute limits (502s) and one "undo that" misread by a fallback model. Fix: `CHAT_MAX_TOKENS` 2000 → 1400 and deterministic quick commands. Rerun: 15/15.
- **Found along the way:**
  - Clicking the button link in the editor navigated the preview away. Fixed: links never navigate in the editor.
  - The larger prompt (about 2.5k tokens) makes Groq TPM the binding free-tier limit. Watch this live.
  - Imported text plates left faint "ghost" boxes. Fixed: the inpainted fill is snapped to the page colour on flat backgrounds.

## 2026-12-21: Conversation engine, redesign and document settings (M1/M2 bridge)
- **Why:** live probing of `v0.1-prototype` found logic errors in the phased conversation:
  - a generic first line became the title;
  - first-message details were dropped;
  - style requests were ignored;
  - "next Friday" was stored literally;
  - fields couldn't be removed.

  Further requirements: print settings that can be changed on the site (not only the design company's), a sleeker site and better templates.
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

## 2026-12-21: M0 live verification and partner research
- **Live (commit 595c5a0):**
  - `/health` shows the chain groq, then cloudflare, then custom (Gemini). Groq answers in about 1.2 s.
  - `check_renderer.py` against production passes everything: 12 template/viewport checks, empty states, and the export at 2382×3369 px.
  - Live FYP E2E: 15/19 pass. The 3 known refine cases fail as expected. **TC-10 failed** with "busy or slow" (HTTP 502). A direct probe of the same request then succeeded every time with the correct CTA. The 502 came from the router treating a provider's invalid-JSON or JSON-mode 4xx reply as final.
- **Fix:**
  - The router now tries the next model on invalid JSON, a JSON-mode 400/422 or a 404.
  - On auth or unsupported-parameter errors it skips to the next provider.
  - pytest: 35 passed.
  - The live E2E now paces itself under the 15/minute per-client limit.
- **Partner studio:** public desk research (kept locally, not published). Key finding: they accept **PDF only (300 dpi, 3 mm bleed, cut marks)**, so the PDF export (M3) is required for real use.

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
