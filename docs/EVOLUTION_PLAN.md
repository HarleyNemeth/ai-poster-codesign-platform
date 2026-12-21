# Project audit, market research and evolution plan (approved 2026-12-21)

> This is the planning document written before the refactor began, kept as a record of the reasoning. The questions and next steps at the end show where things stood then; the current status is in [ROADMAP.md](ROADMAP.md) and [PROGRESS.md](PROGRESS.md).

## Context
The FYP "Accessible Poster Generation Through Conversational AI Co-Design" is now live as a prototype.
- URL: https://ai-poster-codesign.onrender.com
- Repo: `Projects/01-Active/AI-Poster-CoDesign-Platform`
- Current results: 16/19 FYP test cases pass live. All failures are the refine cases. See `docs/ASSESSMENT.md`.

The goal is for it to become two things:
1. A portfolio showcase for employability.
2. A real co-design tool for graphic designers, validated at a graphic design company.

**Constraints (set at the outset):**
- **Hosting:** hosted publicly and free for anyone to use. Quotas are acceptable if daily capacity stays useful. Find workarounds rather than paying.
- **Core principle (from the dissertation):** the LLM produces **code or structure (HTML), not pixels**. Every element stays isolated, so it can be edited individually and kept consistent.
- **LLM:** an open-weight model by default. Proprietary providers (e.g. Gemini) are optional plug-ins only.
- **Imagery:** designers import references, often AI images their clients bring in. The system must **decompose them into editable elements** in its own design model.
- **Job types:** menus (top priority), posters and flyers (core), large-format banners (important).

---

## Phase 1: Audit

### 1.1 The dissertation: idea and method
- **Problem:** non-designers can't produce effective, WCAG 2.2 AA-compliant posters. Canva and Adobe Express leave design and accessibility decisions to the user. Generative image tools produce flat, uneditable pixels with broken text.
- **Approach:**
  - A three-phase conversation (plan, collect, refine).
  - The LLM returns structured JSON, not images.
  - Rendering is deterministic, using HTML/CSS templates.
  - Accessibility is enforced in code (palettes, contrast).
  - Export through html2canvas.
- **Method:** iterative and agile.
  - Baselines from the literature: Canva, Adobe Firefly, Vinci (Guo et al. 2021), and Tang et al. 2024 (designers want AI as a co-creator, not a one-shot generator).
  - Evaluation: Postman and JMeter API tests, 20 manual test cases, AccessScan and WebAIM contrast checks.
- **Findings:** template inference, field collection and export worked. Refine, the call to action, dark mode and the image proxy failed. Responses averaged about 4.7 s with 3 concurrent users.
- **Limitations listed in the report:** single-page posters only, no custom fonts or brand assets, no user study, cost constraints that forced the free GitHub Models tier.

### 1.2 Legacy and current architecture, technical debt
**Current stack (`app/`):**
- A single-file FastAPI backend (`app/main.py`, about 400 lines).
- Plain JS chat (`static/chat.js`) and an iframe renderer (`poster.html`/`poster.js`).
- An OpenAI-compatible LLM client with a model fallback chain.
- pytest (26 tests), a Playwright E2E harness (`tests/e2e/`), GitHub Actions CI, and Render auto-deploy.
- `legacy/` keeps the untouched FYP code.

**Technical debt and fragile areas:**
| Area | Issue | Keep or refactor |
|---|---|---|
| Design model | No real document model. The poster is a fixed HTML skeleton with ~10 fields. Six templates that are CSS variants. No geometry in mm, no layers. | **Replace** with a typed scene-graph schema |
| Refine | No op schema, no intent routing, and the renderer ignores ops (root causes proven on live) | **Rebuild** as typed, validated, undoable operations |
| Export | html2canvas gives an RGB raster at screen DPI. No bleed, trim, CMYK or vector text. **Not print-grade.** | **Replace** with a vector PDF pipeline |
| Accessibility | Contrast is checked only on title/body. Dark-mode labels are 1.26:1 and the vibrant title 3.89:1. | Keep the idea; **rewrite** as a validator over all colour pairs |
| State | Client-side flags in chat.js; the whole conversation is re-sent each turn | **Replace** with explicit session and document state |
| LLM | Proprietary Gemini free tier with per-model daily quotas (20/day on some models) | Keep the client abstraction; **add a multi-provider router, open-weight first** |
| Security | SSRF-guarded proxy (in place); no secrets in repo (in place). The in-memory PNG store is unbounded (DoS risk). There's no rate limiting on `/generate`, so anyone can drain the quota. | Add per-IP rate limits and request size caps |
| Licences | html2canvas (MIT, fine); fonts are the system stack (no licensing issue but not controllable) | Move to bundled **OFL** fonts |

**Worth keeping:**
- The conversational workflow concept and the prompts (as a seed).
- The FastAPI and Pydantic backbone.
- The LLM client and fallback-chain pattern.
- The E2E harness pattern.
- The test-case catalogue (TC-01 to TC-20) as a regression baseline.
- The CI/CD setup.
- The docs (`PROJECT_CONTEXT`, `LEGACY_AUDIT`, `ASSESSMENT`).

### 1.3 Portfolio and skills opportunities (what reviewers notice)
- **A clear domain model:** a typed design-document schema (JSON Schema as the single source, used to generate Pydantic and TS types).
  - It shows architecture thinking.
  - It's the real "isolate every element" story from the dissertation.
- **AI as a command layer:**
  - The LLM emits **typed operations** that are validated, applied and undoable, rather than free text.
  - There's an LLM evaluation harness, with schema-validity rate and op accuracy on a fixed prompt set, tracked in CI.
- **A print-engineering depth that's rare in portfolios:** PDF/X geometry (TrimBox/BleedBox), ICC colour, preflight, and golden-file PDF tests.
- **Resilience engineering:** a multi-provider router with quotas, circuit breakers and graceful degradation (motivated by the real incident where GitHub Models was retired).
- **Edge or browser ML:** OCR and segmentation in the browser (WebGPU/WASM), which gives zero server cost and privacy.
- **Engineering hygiene:**
  - ruff, mypy/pyright, TypeScript strict mode, pre-commit hooks;
  - ADRs (`docs/adr/`), a C4-style architecture diagram, CHANGELOG, semantic versioning;
  - tagged releases (`v0.1-prototype`, then `v1.0-mvp`).
- **A research thread:** extend the dissertation's literature review (below), and run a small usability study with real designers at the design company.

---

## Phase 2: Market and technical research

### 2.1 The landscape
- **Template and design platforms:**
  - Canva (Magic Design), Adobe Express/Firefly, Microsoft Designer: polished, but manual decisions and accessibility checks are left to the user. Canva and Adobe can export CMYK PDFs, but only on paid plans.
  - Kittl and Recraft: vector-oriented; Recraft is strong on vector output and text.
  - Polotno: a commercial SDK on Konva.
- **Generative image tools:**
  - Midjourney, Ideogram (best known for accurate in-image text), Dreamina/CapCut, GPT/Gemini image models.
  - Open models: Qwen-Image-2512 (Apache-2.0, strong text), HiDream-O1 (MIT, self-reported strong text), the FLUX family (licences vary by variant; dev/klein-9B are non-commercial), SDXL (OpenRAIL++).
- **Layered and editable design research, the direct relatives of this project:**
  - **CreatiPoster** (editable multi-layer JSON programs, open code).
  - **Qwen-Image-Layered** (Apache-2.0; decomposes an image into RGBA layers; 20B, so it needs a large GPU).
  - **OmniPSD** (CVPR 2026; layered PSD, uses PaddleOCR for text layers).
  - **LaDe** (CVPR 2026 workshop; RGBA layer generation).
  - **Ming-Image Design-Layer** (reportedly MIT; unverified).
  - **OpenCOLE/COLE** and **Vinci**.

### 2.2 Recurring failures in current tools (the gaps to exploit)
1. **Text accuracy:** dates, prices and names come out garbled or wrong. Vendors (Vistaprint, Lovart) explicitly advise re-typing text after generation.
2. **Resolution:** typical output is about 1024 px. Stretched over an 18×24″ poster that's under 60 DPI, against the 300 DPI print needs.
3. **No print geometry:** wrong aspect ratio, no bleed, no safe zone.
4. **RGB only:** no CMYK or ICC output intent.
5. **Flattened output:** no layers, so a local edit means regenerating everything and losing consistency.
6. **No brand or style consistency** across a set (menu, then matching poster, then banner).
7. **Iteration destroys surrounding elements.** This is the refine problem, and Tang et al. 2024's core complaint.

**The project's thesis lines up directly with gaps 1, 5, 6 and 7:** text is real text, every element is isolated, and edits are scoped operations. Gaps 2, 3 and 4 are solved with a proper print pipeline, not with AI.

### 2.3 Zero-cost building blocks (hosted, free, open)
**LLM (open-weight first, accessed through free hosted inference):**
- **Providers:**
  - **Groq** (open-weight gpt-oss / Qwen; roughly 1,000 requests/day on some models; signup failed once, retry).
  - **Cloudflare Workers AI** (10,000 "neurons"/day free; open models; also hosts the frontend for free).
  - **OpenRouter `:free`** (50/day).
  - **NVIDIA NIM** (free for development, not production).
  - **Gemini** (proprietary, used last).
- **Self-hosting:** anyone can self-host the same open weights with **Ollama/llama.cpp**. On this RX 580 that works through Vulkan, at roughly 18 tokens/s for small models.
- **Model licences:** Qwen3 is Apache-2.0, Gemma 4 is Apache-2.0 (since Apr 2026), gpt-oss is Apache-2.0. **Avoid** Llama (community licence restrictions) and Gemma ≤3 (custom terms) where possible.
- **Status:** Cerebras' free tier ended (trial only) and GitHub Models was retired. **Free tiers are volatile, so the architecture must be multi-provider.**

**Compute for reference-image decomposition: push it to the browser (free, private, scales with users):**
- **OCR:** PaddleOCR.js or Tesseract.js (Apache-2.0); GLM-OCR / 1.4B doc-parsing ONNX via transformers.js on WebGPU.
- **Segmentation:** SlimSAM/SAM-family through transformers.js (Apache-2.0) for click-to-isolate. For background removal use ISNet/U²-Net ONNX (Apache/MIT). **Avoid BRIA RMBG, which is non-commercial.**
- **Text removal from backgrounds:** LaMa inpainting (Apache-2.0) as ONNX in the browser, or CPU on the server.
- **Layout understanding:** an open-weight vision-language model through a free provider (Qwen-VL / Gemma 4 vision) proposes element roles and boxes. OCR then refines them, and the designer confirms.
- **Optional, later:** "high-fidelity decomposition" with Qwen-Image-Layered, either through a user-run free Colab/Kaggle notebook or a free ZeroGPU Space (about 3.5 GPU-minutes/day; free access is uncertain in 2026).

**Print pipeline (server-side, runs on CPU, fits Render free tier's 512 MB):**
- **ReportLab** (BSD): draws directly from the scene graph with **DeviceCMYK colours, embedded fonts, vector text and shapes**.
- **pikepdf** (MPL-2.0): sets TrimBox/BleedBox, the OutputIntent and PDF/X metadata.
- **Pillow ImageCms** (LittleCMS, MIT): converts RGB to CMYK for raster images using an ICC profile.
- **ICC profiles:** use **freely redistributable** ones (e.g. the CTAN "colorprofiles" FOGRA39L). Check each profile's licence; the official ECI/Adobe profiles aren't redistributable.
- **Validation:** **veraPDF** (open source) for PDF/X checks in CI.
- **Avoid** Ghostscript (AGPL) and headless Chromium (RAM-heavy, RGB only) in the hosted path.
- **Fonts:** Google Fonts/OFL only, safe to embed in commercial print.
- **Editor canvas:**
  - Custom **SVG** rendering. It maps 1:1 to vector PDF, keeps text as text, and is accessible.
  - **Konva (MIT)** or **Fabric.js (MIT)** if canvas-based interactions are needed.
  - **Avoid** tldraw (licence and watermark terms) and Polotno (paid).

**Hosting (all free):**
- **Frontend:** **Cloudflare Pages**, or keep serving it from FastAPI.
- **API:** **Render free** (CPU, sleeps when idle).
- **Model weights for the browser:** loaded from the Hugging Face Hub CDN.
- **Projects:** stored in **the browser (IndexedDB) plus exportable `.json` project files**, so no database cost. A free database (Supabase/Neon) only if accounts are needed later.
- **Not used:** Hugging Face Spaces free CPU (2 vCPU, 16 GB), because forum reports in 2026 say free access may have been withdrawn. Oracle Always Free, Google Cloud and Azure all need a card, so they're also out.

### 2.4 Licensing summary for commercial print
- **Safe:** Apache-2.0, MIT, BSD, MPL, OFL (Qwen3, Gemma 4, gpt-oss, Qwen-Image-2512, Qwen-Image-Layered, SlimSAM, LaMa, ReportLab, pikepdf, LittleCMS, Konva, Fabric).
- **Flag:**
  - FLUX dev / klein-9B and BRIA RMBG are non-commercial.
  - Llama has a community licence.
  - Ghostscript is AGPL.
  - Some ICC profiles aren't redistributable.
  - tldraw has watermark/licence terms.
  - **Gemini and Groq are hosted services with changeable terms.** They're fine as interchangeable providers, but never a dependency.
- **AI output copyright:** client-supplied AI reference images may carry uncertain rights. Add a clear notice that the designer is responsible for the rights to imported assets.

---

## Phase 3: Product, refactor and print-pipeline plan

### 3.1 Architecture (keeping the "LLM writes structure, not pixels" thesis)
The **Design Document** is the single source of truth: a typed, versioned JSON scene graph. It's HTML-like in spirit, but constrained so it can be validated, kept accessible and laid out in physical units.
- **Document fields:** trim size (mm), bleed, safe zone, colour mode, brand kit, pages.
- **Element types:** `frame`, `text` (rich runs; font, pt size, leading), `image` (with effective-DPI tracking), `shape`, `group`, `menu_section` / `menu_item` (name, description, price, dietary tags).
- **Every element has:** a stable id, geometry in mm, z-order, a `locked` flag, a style token ref, and a `source` field (`ai`, `user` or `imported`).
- **LLM role:**
  1. **Plan:** choose a layout recipe and style tokens.
  2. **Fill:** structured content.
  3. **Edit:** typed `ops[]` (`add`, `update_style`, `move`, `resize`, `swap_template`, `set_palette`), each validated against the schema and locks, then applied as an undoable transaction.
- **The designer can edit directly at any time.** The AI and the human edit the same document.
- **Renderers:**
  - The browser editor renders SVG for direct manipulation.
  - The server print renderer produces a PDF with bleed and crop marks, CMYK, and embedded fonts.
  - Exports also include PNG (proof) and SVG.
- **Validators** run after every change:
  - accessibility (contrast over all pairs, minimum pt sizes);
  - print preflight (image DPI at placed size, elements outside the safe zone, bleed coverage, overset text, missing fonts).
- **Importer:** turns a reference image into a draft Design Document.
  1. The VLM proposes a layout.
  2. Browser OCR extracts the text and boxes.
  3. Text is inpainted out of the background plate.
  4. Click-to-isolate segmentation cuts out objects.
  5. The colour palette is extracted.
  6. The designer reviews and confirms each detected element.

### 3.2 Directory structure (target)
```
apps/
  web/                 React + TypeScript (Vite) editor: SVG canvas, chat panel, layers, inspector, import wizard
  api/                 FastAPI: routers/, services/{llm_router, design_ops, a11y, preflight, print_pdf, importer}, providers/
packages/
  schema/              design-document JSON Schema (source of truth) -> generated Pydantic + TS types
  templates/           layout recipes (menu, poster, flyer, banner) + style tokens
assets/fonts (OFL), assets/icc (redistributable profiles)
tests/                 api unit, property tests (geometry), golden PDFs, LLM eval set, e2e (Playwright)
docs/                  architecture.md (C4), adr/, research/ (lit review extension), ASSESSMENT.md, progress log, CHANGELOG.md
legacy/                FYP code, untouched
app/                   current prototype. Kept live until v1 replaces it, then moved to legacy/prototype-v0 and tagged
```

### 3.3 Roadmap (each milestone ships to the live URL, behind CI)
- **M0: Stabilise the prototype** (small; from the assessment).
  - Fix R1–R6 and R8.
  - Add per-IP rate limiting.
  - Make `/health` list providers.
  - Add Groq and Cloudflare as open-weight providers ahead of Gemini.
  - Tag `v0.1-prototype`.
- **M1: Foundations.**
  - Monorepo layout.
  - Design Document schema v1 with ADRs.
  - Tooling: ruff, mypy, TS strict mode, pre-commit.
  - The LLM router (multi-provider, quotas, circuit breaker) plus the eval harness.
- **M2: MVP editor and co-design for menus.** Menus are the top priority.
  - Menu layout recipes (A4/A3, 1–2 columns, sections, prices, dietary icons).
  - The SVG editor: select, move, edit text, lock, undo.
  - Chat that produces typed ops (this **fixes refine**).
  - Brand kit (fonts, colours, logo).
  - Accessibility validators.
- **M3: Print-ready export.**
  - ReportLab and pikepdf PDF with 3 mm bleed, crop marks, TrimBox/BleedBox, embedded OFL fonts.
  - CMYK with an ICC output intent, as an option.
  - Preflight report.
  - veraPDF in CI.
  - **Validate with the design company's real print run.**
- **M4: Posters, flyers and banners.**
  - Size presets (A5–A1, DL, roller banner 850×2000 mm, 3×1 m) with large-format DPI rules (about 100–150 effective DPI at viewing distance).
  - Responsive "resize to format" (poster to banner, keeping brand and hierarchy).
- **M5: Reference image import and decomposition** (OCR, inpainting and segmentation in the browser; VLM layout proposal; review wizard).
- **M6: Polish and research.**
  - Multi-page menus.
  - Variants, and a client proof link (a read-only export).
  - Usability study at the design company, compared against the dissertation baseline.
  - Optional: generate AI imagery as assets only, via a free open model (e.g. Workers AI or Qwen-Image), with licence checks.

**The MVP** is M0 to M3, scoped to **menus first**, with poster templates carried over. This mirrors a real job at the design company: take the client's brief or reference, set up the layout, fill the content, let client and designer iterate, preflight, then send the PDF to print.

### 3.4 Verification strategy
- **Unit tests:** schema validation, op application, undo/redo, locks, contrast maths, geometry and unit conversion. Property tests (Hypothesis) for layout and fitting.
- **Type checks:** mypy/pyright, `tsc --strict`, and generated-type drift checks in CI.
- **Print tests:** golden-file PDF assertions with pikepdf, checking:
  - page boxes equal trim + 2×bleed;
  - fonts embedded;
  - colour spaces are DeviceCMYK when CMYK is selected;
  - OutputIntent present;
  - image effective DPI ≥ threshold.
  - veraPDF PDF/X validation also runs in CI.
- **LLM evals:** a fixed dataset of briefs and edit commands, scored on schema-valid rate, op correctness, unintended-change rate (are locked elements untouched?) and latency. Runs nightly against the free providers, with results logged.
- **E2E:** extend the Playwright harness. TC-01 to TC-20 stay as the regression baseline, plus new menu, banner and import scenarios.
- **Qualitative:** a before/after benchmark against the dissertation (same briefs, legacy vs new), and timed tasks with the design company's designers (time to print-ready, number of manual fixes, whether the printer accepted the file).

### 3.5 Risks and trade-offs
- **Free-tier volatility** (already hit twice: GitHub Models retired, Gemini 20/day). Mitigations: a multi-provider router, open weights (portable), graceful degradation, manual editing that always works without AI, and self-hosting docs.
- **Small and free models are weaker.** Mitigations: constrained schemas and ops, few-shot recipes, validation with repair, and an eval harness.
- **Colour accuracy:** a CMYK conversion without the printer's own profile is approximate, and screen soft-proofing is limited. Get the design company's press profile. PDF/X-4 (RGB plus output intent) may be preferable, depending on their RIP.
- **Browser ML depends on the device** (WebGPU coverage, memory). Provide a WASM fallback and a "skip auto-decompose, trace manually" path.
- **Decomposition quality:** imported references will never decompose perfectly, so the human-review step is essential.
- **Scope and UX complexity:** a full editor is a big build. Keep the MVP to menus, and make the AI optional at every step.
- **Render free tier:** 512 MB RAM and cold starts. Mitigations: keep heavy compute out of the API, keep the PDF generation lean, add a warm-up ping.
- **Licences:** enforce an allow-list (Apache/MIT/BSD/MPL/OFL) through a CI licence check (pip-licenses, license-checker).

---

## Phase 4: README outline and living documentation
**README.md outline:**
1. Title and one-line value proposition. Badges: CI, licence, live demo.
2. **Notice near the top:** *"This repository is an active refactor and evolution of my BSc dissertation project (NTU, 2026), being re-architected to modern engineering standards, extended with new features, and progressed toward production use at a commercial print studio."*
3. Demo: live URL, GIF, sample print-ready PDF.
4. **Origin: the dissertation in 60 seconds.** Problem, approach, key findings, and limitations (link to `docs/PROJECT_CONTEXT.md`).
5. **What changed since the dissertation:** a table of measurable upgrades, e.g. 9/20 → 16/19 test cases; vector PDF/X instead of an html2canvas PNG; refine fixed; accessibility violations at 0.
6. Product vision: co-design for menus, posters and banners, with a human-in-the-loop principle.
7. Architecture: a C4 diagram, the Design Document model, the AI-as-operations flow, the print pipeline, links to ADRs.
8. Tech stack and the zero-cost hosting model (and why).
9. Quality: tests, evals, preflight, CI, licence policy.
10. Running locally and self-hosting (Ollama option).
11. Roadmap and progress (milestones M0–M6 with status).
12. Research: the extended literature review and the usability study (link to `docs/research/`).
13. Licence, acknowledgements, contact.

**Living documentation rule (add to CLAUDE.md):**
> When a change ships (a merged commit that alters behaviour, architecture or setup), in the same change:
> 1. update README "What changed" / "Roadmap" if user-visible;
> 2. add an entry to `docs/PROGRESS.md` (date, milestone, what or why, evidence: tests or screenshots);
> 3. add an ADR in `docs/adr/` for any architectural decision;
> 4. update `CHANGELOG.md`.
>
> A milestone is "done" only when its checklist in `docs/ROADMAP.md` is ticked and these docs are current.

A PR template with a checklist enforces the same rule.

---

## Open questions at planning time (status as of the public release)
1. **Print spec:** which file format do they want (PDF/X-1a, X-4 or plain PDF)? Which CMYK profile and press or RIP (e.g. FOGRA39/51)? What bleed and safe zone? Can they share their spec sheet?
2. **Typical jobs:** can we get 5–10 past jobs (menus, posters, banners), anonymised? We'd use the briefs, the AI references clients brought in, and the final artwork as the benchmark and eval set. Is client consent needed?
3. **Users:** is the public tool for any designer, or the design company's designers first? Are accounts or saved projects in the cloud needed, or is local plus file export enough for the MVP?
4. **Banners:** which sizes and materials are the most common, and how far away are they viewed? This sets the DPI rules.
5. **Name and branding** for the product, and how to refer to the design company publicly (decided: only as "a graphic design company").
6. **Free open-weight providers:** resolved. Groq is the primary provider and Cloudflare Workers AI the second, both serving open-weight models ([ADR-001](adr/001-llm-provider-router.md)).

## Next steps as planned (M0 to M3 are now complete; see the roadmap)
1. **Discovery (no code):** gather the design company's spec sheet and 5–10 sample jobs; answer the questions above.
2. **M0 stabilisation batch:** a small, low-risk change that fixes the live accessibility and layout defects, adds rate limiting and the open-weight providers, and tags `v0.1-prototype`. The portfolio stays credible while the rebuild happens.
3. **M1 spike on the riskiest part, the print pipeline:**
   - Write ADR-001 (the Design Document schema) and ADR-002 (the print pipeline).
   - Hand-build one real menu from the design company as a Design Document, then render it to SVG and to a PDF with bleed and CMYK.
   - Validate it with veraPDF and a **real test print at the design company**.
   - This de-risks the core claim before any editor UI is built.
4. Then M2 (the menu editor and co-design ops), followed by README v1 using the outline above.

## Verification for this plan
- **Approval gate:** the plan was approved on 2026-12-21.
- **Proof for each milestone:** its CI suite (unit, type checks, golden PDFs, evals, E2E), a live deploy, and its entry in `PROGRESS.md`.

## Key sources
- **Competitors and failures:**
  - [Recraft poster roundup](https://www.recraft.ai/blog/best-ai-poster-generators-2026)
  - [Dreamina 2026 comparison](https://dreamina.capcut.com/ai-image/best-ai-poster-design-tools-2026-dreamina-canva-adobe-express-midjourney)
  - [Vistaprint AI poster guidance](https://www.vistaprint.com/hub/ai-for-poster-design/)
  - [instantprint AI print-ready](https://www.instantprint.co.uk/printspiration/print-design-tips/ai-print-ready-artwork)
  - [Lovart print guide](https://www.lovart.ai/pt/blog/complete-guide-ai-poster-design-printing)
- **Open models and licences:**
  - [Qwen-Image report](https://arxiv.org/html/2508.02324)
  - [Qwen-Image-Layered (Apache-2.0)](https://huggingface.co/Qwen/Qwen-Image-Layered)
  - [HiDream-O1](https://huggingface.co/HiDream-ai/HiDream-O1-Image)
  - [BentoML open image models](https://www.bentoml.com/blog/a-guide-to-open-source-image-generation-models)
  - [Gemma 4 Apache-2.0](https://opensource.googleblog.com/2026/03/gemma-4-expanding-the-gemmaverse-with-apache-20.html)
  - [Open LLM licence guide](https://wz-it.com/en/knowledge/ki/open-llm-licenses-commercial-use/)
- **Layered design research:**
  - [CreatiPoster](https://arxiv.org/html/2506.10890)
  - [OmniPSD](https://openaccess.thecvf.com/content/CVPR2026F/papers/Liu_OminPSD_Layered_PSD_Generation_with_Diffusion_Transformer_CVPRF_2026_paper.pdf)
  - [LaDe](https://openaccess.thecvf.com/content/CVPR2026W/CVEU/html/Lungu-Stan_LaDe_Unified_Multi-Layered_Graphic_Media_Generation_and_Decomposition_CVPRW_2026_paper.html)
  - [Ming-Image Design-Layer](https://www.digitalapplied.com/blog/ming-image-design-layer-open-weights-editable-graphics)
- **Free inference and hosting:**
  - [Free LLM API limits (requesty)](https://www.requesty.ai/blog/free-llm-apis)
  - [continuumcode free LLM API](https://continuumcode.ai/guides/free-llm-api/)
  - [HF ZeroGPU docs](https://huggingface.co/docs/hub/spaces-zerogpu)
  - [HF free CPU complaint thread](https://discuss.huggingface.co/t/official-community-complaint-revert-free-cpu-basic-spaces-and-remove-anti-developer-sdk-restrictions/177703)
  - [Groq rate limits](https://console.groq.com/docs/rate-limits)
- **Browser ML:**
  - [PaddleOCR.js](https://www.paddleocr.ai/v3.6.0/en/version3.x/inference_deployment/cross_platform/browser.html)
  - [transformers.js WebGPU](https://www.sitepoint.com/webgpu-vs-webasm-transformers-js/)
  - [GLM-OCR ONNX](https://huggingface.co/wolfofbackstreet/GLM-OCR-ONNX-q4f16)
- **Local RX 580:** [RX 580 Vulkan guide](https://dev.to/aivisionslab/running-local-ai-on-an-amd-rx-580-in-2026-the-complete-vulkan-guide-52a5)
- **Print and colour:**
  - [PDF/X explainer](https://img.ly/blog/what-does-print-ready-pdf-mean-understanding-pdf-x-standards-for-professional-printing/)
  - [CTAN colorprofiles](https://ctan.org/tex-archive/support/colorprofiles)
  - [LittleCMS](https://Www.wikipedia.org/wiki/LittleCMS)
  - [WeasyPrint](https://pypi.org/project/weasyprint/44)
- **Editors:**
  - [tldraw licence](https://tldraw.dev/legal/tldraw-license)
  - [Konva](https://konvajs.org/docs/guides/best-canvas-library.html)
  - [Polotno pricing](https://polotno.com/pricing)
