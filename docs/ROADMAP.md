# Roadmap

This is the working checklist for [`EVOLUTION_PLAN.md`](EVOLUTION_PLAN.md), approved 2026-12-21. A milestone is **done** only when:
- every box below is ticked,
- CI passes,
- the change is live,
- `PROGRESS.md`, `CHANGELOG.md` and the README are up to date.

**Principles (kept from the FYP):**
- The LLM writes **structure, never pixels**. Every design element is isolated and editable.
- Rendering is deterministic.
- Accessibility and print rules are enforced in code.
- The human stays in the loop.
- Everything is **zero-cost**, with an open-weight model as the default.

## Discovery (with the design company, no code)
- [x] Public desk research (kept locally). Their published spec is PDF only, 300 dpi, 3 mm bleed and cut marks; **PNG isn't accepted**
- [ ] Print spec sheet details not public: PDF/X flavour, CMYK profile, litho vs digital, safe zone (deferred; the user will provide these later)
- [ ] 5–10 anonymised past jobs (menus, posters, banners), including the AI reference images clients brought in
- [ ] Common banner sizes, materials and viewing distances
- [x] The partner is referred to publicly only as "a graphic design company"
- [ ] Choose a product name
- [ ] Accounts: retry the Groq sign-up; create a free Cloudflare account

## M0: Stabilise the prototype → `v0.1-prototype`
- [x] R1/R2/R9: contrast enforced for every text/background pair (meta labels, title on coloured templates)
- [x] R3/R4/R5: the poster is a fixed-aspect page scaled to fit, so the layout no longer collapses or clips
- [x] R6: hide the brand bar and alert banner when they're empty
- [x] R8: show the tip only before details are added
- [x] Per-IP rate limiting on `/generate`; cap on the PNG store
- [x] `/health` reports the provider chain
- [x] Multi-provider fallback (open-weight providers first, Gemini last). Code is done; it needs a Groq or Cloudflare key on Render to go live
- [x] Living docs: PROGRESS, CHANGELOG, README notice
- [x] Verified live (16/19 FYP cases; only refine fails, as planned for M2). Tag `v0.1-prototype` on f2f63f1

## M1: Foundations
- [ ] Monorepo layout (`apps/web`, `apps/api`, `packages/schema`)
- [x] ADR-002: conversation engine (single grounded turn)
- [x] ADR-003: design document + catalogue + AI-controlled tools; ADR-004: reference-image import
- [ ] ADR-005: print pipeline
- [x] Design document v1: content, design axes, background, per-element overrides, custom elements, menus (`catalog.json` + `design_ops.py`)
- [ ] Design Document JSON Schema v1, with generated Pydantic and TS types
- [ ] Tooling: ruff, mypy, TS strict mode, pre-commit, licence allow-list check
- [x] LLM router (quotas, cooldowns, auth/retired-model benching) and conversation eval harness (`tests/eval/`, 20 scenarios)
- [ ] **Spike:** one real menu from the design company, hand-built as a Design Document, rendered to SVG and a PDF with bleed, then test-printed

## M2: Menu co-design MVP
- [x] Menu layout recipes (classic, columns, modern; 4 menu presets; sections, prices with leaders, dietary tags + legend, grow-to-fill)
- [x] Direct manipulation on the HTML renderer: click to select, drag, double-click edit, arrow nudge, lock, undo/redo
- [ ] SVG editor and layers panel
- [x] Refine fixed via validated content/style changes (TC-08, TC-09, TC-16 pass). The interim contract is ADR-002
- [x] Chat produces typed ops on element ids (`elements`/`add`/`remove`/`menu`/`background`), validated and grounded
- [ ] Brand kit (OFL fonts, colours, logo)
- [ ] Accessibility validator over all pairs and minimum sizes

## M3: Print-ready export → `v1.0-mvp`
- [x] Interim print PDF (raster 300 dpi, bleed, crop marks)
- [x] ReportLab + pikepdf PDF: 3 mm bleed, crop marks, TrimBox/BleedBox, embedded fonts, vector text (ADR-005)
- [x] Optional CMYK with ICC output intent (FOGRA39 from CTAN colorprofiles), PDF/X-4 structure, K-only black text
- [x] Preflight report (bleed, effective DPI, text size, trim/safe zone, real-background contrast, ink coverage); "is it ready to print?"
- [x] Structural PDF tests in pytest and CI (`test_print_pdf.py`, `check_print.py`); veraPDF can't validate PDF/X, so the external PDF/X check is the design company's prepress trial below
- [ ] Vector shapes/plates (today they are in the 300 dpi art layer); the design company's own press profile
- [ ] Meets the design company's published spec (PDF, 300 dpi, 3 mm bleed, cut marks), and a real print is accepted by the design company

## M4: Posters, flyers and banners
- [x] User-adjustable page set-up: A6–A1, DL, square, roller banner 850×2000 mm, 3×1 m, custom; orientation, bleed, safe margin, DPI
- [ ] Business card, pavement sign, exhibition panel presets; large-format DPI rules
- [x] Designs reflow to any page size (relative units; banner grid); every preset is checked on A4 and 3×1 m
- [ ] "Resize to format", keeping hierarchy and brand

## M5: Reference image import
- [x] Browser OCR → positioned text elements; inpainting to clean the background plate (Tesseract.js, ADR-004)
- [x] Object cut-outs on flat backgrounds → image elements; colour extraction
- [x] Import v2: PP-OCRv5 text detection, glyph + glow masks, MI-GAN / exact-fill cleanup, plates → badges/filled text, lettering pictures, original kept for comparison; `import_bench.py` quality benchmark
- [ ] Click-to-isolate segmentation (SAM) for photos; neon/glow lettering cleanup
- [ ] VLM layout proposal; review wizard to confirm each element

## M6: Polish and research
- [ ] Multi-page menus, variants, read-only client proof link
- [ ] Usability study at the design company vs the dissertation baseline
- [ ] Optional: AI asset generation via a free open model (licence-checked)
