# AI Co-Design Event Poster Assistant

A conversational AI web app for co-designing **accessible (WCAG 2.2 AA), print-ready posters, flyers, banners and menus**. You describe the job and ask for changes in plain language. Every element stays editable.

> **🚧 Refactor and evolution in progress**
> This repository is an active refactor and evolution of my BSc dissertation project, *"Accessible Poster Generation Through Conversational AI Co-Design"* (NTU, 2026). It's being re-architected to modern engineering standards, extended with new features, and taken toward production use at a commercial print studio.
> The goal is print-ready co-design for menus, posters, flyers and banners. See [`docs/EVOLUTION_PLAN.md`](docs/EVOLUTION_PLAN.md) and [`docs/ROADMAP.md`](docs/ROADMAP.md).

**Live app:** https://ai-poster-codesign.onrender.com (the free tier sleeps when idle, so the first load can take about a minute)

### Dissertation-faithful prototype (`v0.1-prototype`)
The build closest to the dissertation, the original three-phase plan → collect → refine flow with the bugs fixed and deployed, is preserved at the [`v0.1-prototype` tag](https://github.com/HarleyNemeth/ai-poster-codesign-platform/tree/v0.1-prototype).
The code exactly as submitted is in [`legacy/`](legacy/). Later versions are measured against both.

## How it works
- **One conversation, no fixed phases.** Describe the event in your own words, in any order. Each message is one model call. The call sees today's date, the current poster and the assistant's last message, so it can resolve "next Friday", answer "yes" to its own question, and apply corrections like "actually it's the 21st".
- **Content and style in the same message.** "Move it to the Town Hall and make it dark with a green accent" updates both.
- **A real design catalogue** (`app/static/catalog.json`, [ADR-003](docs/adr/003-design-document-and-catalogue.md)):
  - 16 presets: posters (Minimal, Editorial, Bold, Gallery, Festival, Botanical, Retro, Playful, Headline…) and menus (Classic, Bistro, Chalkboard, Modern);
  - 12 layouts, 20 colour palettes, and 20 type pairings over 25 open-licence fonts.
  - Change one aspect at a time ("try the forest palette", "use the masthead layout", "set the title in Playfair Display").
- **Design tools you ask for instead of clicking buttons.** Each one is validated, explained and undoable:
  - **Move and arrange:** "move the title to the top", "centre the title", "nudge the button left", "make this bigger".
  - **Restyle elements:** colour, fill, font, weight, case, letter-spacing, shadow, outline or highlight, rotate, opacity, layer order, hide, lock.
  - **Add elements:** badges and stickers, QR codes (they default to the booking link), shapes, lines, text boxes, pictures.
  - **Backgrounds:** colour, gradient, image with blur and overlay.
  - "What can you do?" lists everything, and the suggestion chips surface features as you go.
- **Direct manipulation too.** Click an element to select it (the assistant then knows what "this" means). Drag to move it, double-click to edit text, use the arrow keys to nudge. Undo and redo work through Ctrl+Z, the buttons, or by asking "undo that".
- **Menus:** "Starters: soup £6.50, burrata £9 (v)" builds sections, items with dot leaders, prices, dietary tags and a legend.
  - Later edits work in words: "the burrata is now £10", "move the hake to specials".
  - **Prices are never invented.** Any price you didn't type is left blank and flagged.
- **Import a reference image** ([ADR-004](docs/adr/004-reference-image-import.md)). Use the paperclip, drag and drop, or paste. Then choose:
  - **Rebuild as an editable design.**
    - A text detector (PaddleOCR PP-OCRv5, in the browser) finds every line, including display and script type, and Tesseract reads it.
    - Text, glows and plates are masked letter by letter. The background is rebuilt with exact fills on flat artwork and the MI-GAN inpainting model on textures.
    - Buttons, labels and round stickers come back as editable filled text or badges. Decorative lettering it can't read is kept as a picture until you tell it the words.
    - The AI labels the title, date, venue and button from the text only. "Show the original image" lets you compare.
  - Or use the image as a **background**, a **picture** or a **logo**.
  - Uploaded images stay in your browser (IndexedDB) and are never sent during import. Only the print PDF step sends the rendered page, and nothing is stored.
- **The model proposes, the code decides** ([ADR-002](docs/adr/002-conversation-engine.md)). The model returns structured JSON only, then the server:
  - validates every field: ISO dates, 24 h times, length caps, colour hex codes;
  - rejects links, emails and phone numbers that the user never typed;
  - merges the changes, including removals;
  - writes the reply itself, so "Updated the venue" is only said when the venue changed.
- **Page set-up is yours.** Choose from A6–A1, DL, square, roller banner, 3 × 1 m banner or a custom size, in portrait or landscape. Bleed, safe margin and export DPI can all be adjusted. Typography scales with the page, and long text shrinks to fit instead of clipping.
- **Export:**
  - **Print PDF** ([ADR-005](docs/adr/005-print-pipeline.md)):
    - real vector text with embedded fonts, set exactly where the editor shows it, on 300 dpi artwork;
    - **CMYK (FOGRA39) with PDF/X-4 structure** by default: black text printed as 100% K, trim plus bleed, crop marks, TrimBox/BleedBox;
    - RGB is an option. If the print server is unavailable, a raster PDF is made in the browser instead.
  - **Preflight:** ask "is it ready to print?". It checks bleed, picture resolution, text size, the trim and safe margin, contrast against what's really behind each word, and ink coverage.
  - **PNG:** for screens and proofs.
- **Accessibility in code:** every text and background pair is checked against WCAG AA after every change and corrected automatically.

## Stack (100% free tier)
| Part | Technology |
|---|---|
| Backend + static UI | FastAPI (`app/main.py`), served by uvicorn |
| Frontend | Plain HTML/CSS/JS chat (`app/static/index.html`, `chat.js`) plus the design renderer in an iframe (`poster.html`, `poster.js`, `catalog.json`). Export via html2canvas (MIT) and jsPDF (MIT). Fonts are Google Fonts under OFL/Apache |
| Image import | `importer.js` (browser): PaddleOCR PP-OCRv5 detector (Apache-2.0) and MI-GAN inpainting (MIT) on onnxruntime-web (MIT), Tesseract.js v7 (Apache-2.0) for reading, plus object cut-outs. QR codes via qrcode-generator (MIT) |
| Print | `print_pdf.py` + `preflight.py`: ReportLab (BSD), pikepdf (MPL-2.0), Pillow/LittleCMS (MIT-style), FOGRA39 + sRGB ICC profiles from CTAN (`app/icc/README.md`) |
| Design operations | `app/design_ops.py`: validates and applies element, menu and background operations against the catalogue |
| Conversation engine | `app/assistant.py`: prompt, validation, grounding, merge and reply composition (`POST /chat`) |
| LLM | A provider router over OpenAI-compatible endpoints. **Open-weight models come first** (gpt-oss / Qwen3 via the Groq, Cloudflare Workers AI or OpenRouter free tiers, or self-hosted Ollama), with Google Gemini's free tier as a fallback. A model that hits its quota is skipped for a cooldown. GitHub Models, used by the FYP, was retired in July 2026. |
| Hosting | Render free web service (`render.yaml`) |
| CI/CD | GitHub Actions runs pytest and a real-browser job. The browser job checks WCAG contrast and overflow across templates and page formats, then runs the FYP test cases end to end against a deterministic stub model. Render auto-deploys `main` only after the checks pass |

## Run locally
```powershell
python -m venv .venv
.venv\Scripts\pip install -r app/requirements.txt -r app/requirements-dev.txt
copy .env.example .env        # then put your Gemini API key in LLM_API_KEY
.venv\Scripts\python -m pytest -q
cd app
..\.venv\Scripts\python -m uvicorn main:app --env-file ..\.env --reload
```
Then open http://localhost:8000.

## Deployment
Every push to `main` runs the CI tests. When they pass, Render rebuilds and redeploys automatically (`autoDeployTrigger: checksPass`).
The `LLM_API_KEY` secret is set in the Render dashboard and is never committed.

### Free-tier limits
- **Cold starts:** Render free services sleep after about 15 minutes idle, so the first visit takes up to about a minute. The page shows a "waking up" message while this happens.
- **AI quota:** free tiers are rate-limited per minute and per day. The router fails over across providers and models. Per-client and global daily budgets (`RATE_LIMIT_*`, `GLOBAL_LIMIT_PER_DAY`) stop one visitor from draining the shared quota. When a limit is hit, users see a "please wait" message.

## Known limitations
- **Print PDF:**
  - Text is vector, but shapes, plates and pictures are a 300 dpi art layer. Text with effects (shadow, glow, outline, rotation) stays in the art layer.
  - The PDF/X-4 structure is tested, but full conformance awaits the design company's prepress check.
  - CMYK uses the generic FOGRA39 coated profile until the design company's own press profile is known.
  - To build the PDF, the rendered design (not your original uploads) is sent to the server. It's processed in memory and not stored.
- **Import is approximate:**
  - Fonts aren't identified; a close catalogue font is used, and you can ask for any font by name.
  - Glowing neon script leaves a faint haze where the glow met a textured background.
  - Objects are only cut out on flat backgrounds.
  - The first rebuild downloads about 33 MB of models, which are then cached.
  - Text on busy photos or at strong angles may be missed.
- **Elements:** roles (title, tagline, details…) plus custom elements. There's no grouping, layers panel or multi-page menus yet.
- **Projects are kept in the browser:** the design is in localStorage and images are in IndexedDB. There are no accounts or sharing.

## What changed from the FYP code (`legacy/` → `app/`)
- **Wix replaced:** the chat is now a plain web page served by the same backend, so there's one URL and no cross-origin iframe problems.
- **Provider-agnostic LLM client:** works with any OpenAI-compatible endpoint, with a model fallback chain. GitHub Models, used by the FYP, was retired. All configuration comes from environment variables. There's a `/health` endpoint, and rate limits are handled.
- **Quick-win fixes:**
  - `dark_mode` can now be selected (TC-20).
  - User capitalisation is preserved.
  - The "gov/yes/follow" keyword trap is removed.
  - CTA fields are collected and rendered, including URL, phone and email (TC-10).
  - Missing fields are listed individually.
  - Messages are honest: no "updated" when nothing changed (TC-07).
  - The image proxy follows redirects and is protected against SSRF.
- **Direct download:** PNGs download directly in the browser, so pop-ups aren't needed.
- **Fixed A4 page (M0):**
  - The poster is a fixed A4 page scaled to fit any screen. The government layout no longer collapses, mobile no longer clips, and the export is the same at any window size.
  - Every text and background pair is checked for WCAG AA contrast and corrected automatically. This fixed the dark-mode labels at 1.26:1 and the vibrant title at 3.89:1.
  - A CI job renders all six templates in a real browser and fails the build on any contrast failure or clipping.
- **Tests:** there's now an automated pytest suite (`tests/`) with the LLM mocked.
- **Conversation engine (after v0.1):** the plan, government-question and collect phases are replaced by a single grounded turn. This fixes:
  - the title being taken from a generic first line;
  - details from the first message being dropped;
  - "next Friday" being stored literally;
  - style requests being ignored, so refine now works (TC-08, TC-09 and TC-16 pass);
  - fields that couldn't be removed.
- **Conversation eval set** (`tests/eval/`): 39 multi-turn scenarios, run against real models. They cover the FYP failures above plus element operations, selection, menus, presets, help, undo and import intents. All checks pass on the open-weight chain (see `docs/PROGRESS.md`).
- **Redesign:** a calm editorial interface set in Cormorant Garamond and Inter. Six poster designs were rebuilt from scratch, with real typographic hierarchy and formatted dates and times ("Sat 14 March 2027", "7.30pm").
- **Document settings:** page format, orientation, bleed, safe margin and DPI are now user settings, and there's a print PDF with crop marks.
- **Print pipeline (M3):** the PDF is no longer a screenshot. It has vector text and is CMYK PDF/X-4 with K-only black, plus a printer-style preflight (`tests/e2e/check_print.py` in CI).

## Repository layout
| Path | Contents |
|---|---|
| `app/` | The deployed application (`print_pdf.py` + `preflight.py` for print, `icc/` profiles with licence notes) |
| `tests/` | pytest suite. `tests/e2e/` holds the Playwright FYP test-case run, the co-design suite (`run_codesign.py`), the print pipeline check (`check_print.py`), the import quality benchmark (`import_bench.py`), the renderer and design-catalogue checks, and a stub LLM. `tests/eval/` holds the live conversation eval |
| `legacy/` | The FYP source exactly as submitted (read-only reference) |
| `docs/` | Project context, legacy audit, assessment, evolution plan, roadmap, progress log |
