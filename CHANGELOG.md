# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [SemVer](https://semver.org/).

## [Unreleased]
### Added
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
### Fixed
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
