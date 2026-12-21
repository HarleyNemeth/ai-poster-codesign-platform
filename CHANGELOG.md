# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [SemVer](https://semver.org/).

## [Unreleased]
### Security
- `/img-proxy` is hardened against DNS rebinding (the connection is pinned to the address that passed the public-IP check), serves raster images only (confirmed by file signature, so SVG with script is refused), adds `nosniff` and a sandboxing CSP, and streams with a 5 MB cap.

### Added
- README screenshots and `tests/e2e/make_screenshots.py`, which regenerates them from a running app.
- **Print pipeline** ([ADR-005](docs/adr/005-print-pipeline.md)):
  - `POST /print/pdf` builds the print PDF on the server from a browser snapshot: vector, searchable text with embedded Google Fonts, set exactly where the editor shows it, on a 300 dpi art layer.
  - **CMYK mode (the default):** a FOGRA39 conversion, K-only black text, crop marks in the registration colour, and PDF/X-4 structure (OutputIntent with the embedded profile, XMP, TrimBox/BleedBox).
  - **RGB mode** is also available.
  - The raster PDF remains as an automatic fallback.
  - New setting: Print settings → Colour.
- **Preflight:**
  - Available as `POST /print/preflight`, and by asking "is it ready to print?" (a quick command, no model call).
  - Checks: bleed, export and picture effective DPI against a size-based target, minimum text size, trim and safe-margin violations, contrast against the real pixels behind each word, total ink against 330 %. It also reports text kept as artwork and why.
  - A summary is also shown after every PDF that isn't "ready".
- **Import v2** ([ADR-004 amendment](docs/adr/004-reference-image-import.md)):
  - **Detection:** the PaddleOCR PP-OCRv5 text detector (ONNX, in the browser) with per-line Tesseract reading. Decorative lettering that can't be read is kept as a lettering picture ("retype it" puts real text in its place).
  - **Masks:** glyph-accurate masks including glow and shadow.
  - **Cleanup:** surface-aware, with exact fills on flat art and MI-GAN inpainting on textures.
  - **Rebuilt plates:** button and label plates become filled or rounded text, and round stickers become badges, keeping their rotation.
  - **Grouping:** date lines are kept separate.
  - **Original image:** kept for comparison ("show the original image as the background").
  - **Low-confidence reads** are named in the reply.
- **Tests:**
  - `tests/test_print_pdf.py`: 12 tests on PDF/X-4 structure, the endpoints, CMYK art, embedded fonts, extractable text, K-only black, RGB mode, font fallback and preflight rules.
  - `tests/e2e/check_print.py`: 11 browser checks, including text knocked out of the artwork, effects falling back to artwork, chat preflight and the raster fallback. Runs in CI.
  - `tests/e2e/import_bench.py`: an import quality benchmark with ground-truth clean backgrounds.
  - 5 new unit tests for import rebuild, background switching, lettering retype and the preflight command.
- **Design catalogue** (`app/static/catalog.json`, [ADR-003](docs/adr/003-design-document-and-catalogue.md)): 16 presets (10 poster, 4 menu, plus the original ids as aliases), 12 layouts, 20 palettes, 20 type pairings over 25 OFL/Apache fonts. Layout, palette and fonts can each be switched on their own.
- **AI-controlled design tools** (`app/design_ops.py`): place, move and nudge, align, size, colour/fill, font/weight/case/spacing, effects, rotate, opacity, layer order, hide and lock on any element; add badges, QR codes, shapes, lines, text and pictures; gradient and image backgrounds with blur and overlay. A "What can you do?" help reply and context-aware suggestion chips.
- **Menus:** sections, items, prices with leaders, dietary tags and legend, currency; editing in words (update, move, rename, reorder, remove). Prices must appear in the user's text.
- **Direct manipulation:** click to select (the selection is passed to the model), drag to move, double-click to edit text, arrow-key nudge, Delete; undo/redo through the buttons, Ctrl+Z or by asking.
- **Reference-image import** (`app/static/importer.js`, `POST /import/analyse`, [ADR-004](docs/adr/004-reference-image-import.md)): rebuild as positioned, editable elements (browser OCR, inpainted background plate, object cut-outs, LLM role labelling from text only), or use as background, picture or logo. Upload via paperclip, drag-and-drop or paste. Images are kept in IndexedDB and never uploaded.
- Tests: `tests/test_design_ops.py` (40 tests); `tests/e2e/check_designs.py` (every preset as poster and menu, on A4 and a 3×1 m banner, plus feature cases); `tests/e2e/run_codesign.py` (20 browser checks: layout by chat, select + "make this bigger", drag, undo/redo, inline edit, badge/QR/palette, help, menu, import rebuild and background, persistence, PDF); 19 new real-model eval scenarios (39 total). Both new browser suites run in CI.
- `POST /chat` conversation engine (`app/assistant.py`, [ADR-002](docs/adr/002-conversation-engine.md)): one grounded, validated turn per message, with relative dates, corrections, removals, and content and style in the same message.
- Document settings: page format (A6–A1, DL, square, roller banner, 3×1 m banner, custom), orientation, bleed, safe margin, export DPI and print guides. All of them persist in the browser.
- Print PDF export: trim plus bleed, crop marks and a slug line at 300 dpi (raster, interim until M3).
- `tests/eval/`: 20 multi-turn conversation scenarios run against real models.
- `tests/e2e/fake_llm.py` speaks the `/chat` protocol, and CI runs the FYP browser test cases against it.
- Renderer checks for other formats (A6 landscape, DL, roller banner) and long-content stress (no overflow).
- `docs/EVOLUTION_PLAN.md` (audit, research and plan), a milestone `docs/ROADMAP.md`, `docs/PROGRESS.md` and this changelog.
- LLM provider router: Groq, Cloudflare Workers AI, OpenRouter and Ollama (open-weight, tried first), then Gemini, then a custom provider. Models are skipped for a cooldown after a 429 ([ADR-001](docs/adr/001-llm-provider-router.md)).
- Per-client and global daily request budgets on `/generate`.
- `/health` lists the provider chain and the deployed commit (`version`).
- `tests/e2e/check_renderer.py` and a CI `renderer` job (WCAG contrast on every text pair, no clipping, export size).
### Changed
- Renderer v2: token-based CSS, fonts loaded on demand, shrink-to-fit plus menu grow-to-fill, element placement with collision avoidance, and contrast enforced against the real backdrop (gradient, image or shape) with a halo fallback.
- The title scale range is now 0.5–2.5. The `/chat` document size limit was raised to 60 000 characters. "New poster" is now "New design".
- The interface was redesigned: a calm editorial layout set in Cormorant Garamond and Inter, a single accent colour, and suggestion chips.
- All six poster designs were rebuilt (Minimal, Editorial, Bold, Corporate, Public notice, Dark). They have real typographic hierarchy, a tagline, formatted dates and times, and typography that scales with the page size.
- The router uses `qwen/qwen3.8-27b` on Groq (`qwen3-32b` was retired). A 404 benches a model for an hour, and a 401/403 benches the whole provider.
- The poster is a fixed A4 page scaled to fit the preview. PNG export is 2382×3369 px (about 288 DPI).
- Layout composition fills the page instead of stretching rows.
### Changed
- README rewritten for public release: the dissertation (problem, approach, tools, results, lessons), continued development, comparison with existing tools, architecture, testing evidence, skills and limitations.
- The chat shows uploads as "Attached: name" and print-check items as "Fix / Check / Note" (no emoji or dingbats).
### Removed
- The desk research note about the partner studio is now kept locally rather than published.
- Legacy endpoints with no callers in the current UI: `/generate` (the FYP plan/collect/refine flow, plus its prompts) and `/store-png` + `/dl` (the server-side PNG store). The original code remains in `legacy/` and the `v0.1-prototype` tag; the router and rate-limit tests now run through `/chat`.
### Fixed
- "Make this red" with an element selected sometimes recoloured the whole palette on the live model. Colour requests on a selection are now applied in code, with no model call.
- Print PDF: html2canvas set the second line of tight headings slightly too low; vector text now matches the editor.
- CI: TC-13 (input locked while waiting) was flaky against the instant stub model on Linux runners. It now records the controls' state while the `/chat` request is in flight.
- Clicking the button link inside the editor no longer navigates the preview away.
- R1: dark-mode meta labels were 1.26:1 contrast.
- R2: the vibrant title was black on red.
- R9: contrast is now enforced on every rendered text element.
- R3: the government sidebar layout never appeared.
- R4: the poster was clipped on mobile.
- R5: rows were stretched.
- R6: the empty brand bar and the placeholder alert banner are hidden.
- R8: the "add details" tip appeared after details were added.
- The in-memory PNG store is now capped (20 entries, 8 MB each).
- Live 502 "busy or slow": the router now fails over when a model returns invalid JSON, a JSON-mode 400/422 or a 404. Auth and other provider-level errors skip to the next provider.

## [0.0.2]: 2026-12-20
### Changed
- LLM provider changed from GitHub Models (retired) to any OpenAI-compatible endpoint, with Gemini as the default and a model fallback chain.
### Fixed
- Plan-mode template validation, dark-mode palette, CTA rendering, case preservation and list-wrapped JSON replies.

## [0.0.1]: 2026-12-20
### Added
- Deployable prototype: a standalone chat UI replacing Wix, FastAPI backend, SSRF-safe image proxy, pytest suite, CI and Render Blueprint.
