# AI Co-Design Event Poster Assistant

A conversational AI web app that helps non-designers create **accessible (WCAG 2.2 AA) event posters** through natural-language co-design.

> **🚧 Refactor and evolution in progress**
> This repository is an active refactor and evolution of my BSc dissertation project, *"Accessible Poster Generation Through Conversational AI Co-Design"* (NTU, 2026). It's being re-architected to modern engineering standards, extended with new features, and taken toward production use at a commercial print studio.
> The goal is print-ready co-design for menus, posters, flyers and banners. See [`docs/EVOLUTION_PLAN.md`](docs/EVOLUTION_PLAN.md) and [`docs/ROADMAP.md`](docs/ROADMAP.md).

**Live app:** https://ai-poster-codesign.onrender.com (the free tier sleeps when idle, so the first load can take about a minute)

### Dissertation-faithful prototype (`v0.1-prototype`)
The build closest to the dissertation, the original three-phase plan → collect → refine flow with the bugs fixed and deployed, is preserved at the [`v0.1-prototype` tag](https://github.com/HarleyNemeth/ai-poster-codesign-platform/tree/v0.1-prototype).
The code exactly as submitted is in [`legacy/`](legacy/). Later versions are measured against both.

## How it works
- **One conversation, no fixed phases.** Describe the event in your own words, in any order. Each message is one model call. The call sees today's date, the current poster and the assistant's last message, so it can resolve "next Friday", answer "yes" to its own question, and apply corrections like "actually it's the 21st".
- **Content and style in the same message.** "Move it to the Town Hall and make it dark with a green accent" updates both. The assistant picks one of six designs: Minimal, Editorial, Bold, Corporate, Public notice and Dark.
- **The model proposes, the code decides** ([ADR-002](docs/adr/002-conversation-engine.md)). The model returns structured JSON only, then the server:
  - validates every field: ISO dates, 24 h times, length caps, colour hex codes;
  - rejects links, emails and phone numbers that the user never typed;
  - merges the changes, including removals;
  - writes the reply itself, so "Updated the venue" is only said when the venue changed.
- **Page set-up is yours.** Choose from A6–A1, DL, square, roller banner, 3 × 1 m banner or a custom size, in portrait or landscape. Bleed, safe margin and export DPI can all be adjusted. Typography scales with the page, and long text shrinks to fit instead of clipping.
- **Export:**
  - **Print PDF:** trim plus bleed, crop marks and a slug line, at 300 dpi. This follows the common printer spec of PDF, 300 dpi, 3 mm bleed and cut marks.
  - **PNG:** for screens and proofs.
  - Both are raster for now. A vector, CMYK PDF/X is milestone M3.
- **Accessibility in code:** every text and background pair is checked against WCAG AA after every change and corrected automatically.

## Stack (100% free tier)
| Part | Technology |
|---|---|
| Backend + static UI | FastAPI (`app/main.py`), served by uvicorn |
| Frontend | Plain HTML/CSS/JS chat (`app/static/index.html`, `chat.js`) plus the poster renderer in an iframe (`poster.html`, `poster.js`). Export via html2canvas (MIT) and jsPDF (MIT). OFL fonts: Cormorant Garamond, Inter, Anton, Space Grotesk |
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
- **The export is raster:** the PDF holds a 300 dpi RGB image. A vector, CMYK PDF/X with embedded fonts is milestone M3.
- **A fixed set of elements:** title, tagline, details, description, button, logo and image. Free placement, menus and a full element editor come with the Design Document model (M1–M2).
- **Image URLs only:** logos and hero images can only be added by URL. There's no upload yet, and reference-image import is milestone M5.
- **Projects are kept in the browser:** a poster is saved to localStorage, with no accounts or sharing.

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
- **Conversation eval set** (`tests/eval/`): 20 multi-turn scenarios built from the failures above, run against real models. Currently 58/58 checks pass on the open-weight chain.
- **Redesign:** a calm editorial interface set in Cormorant Garamond and Inter. Six poster designs were rebuilt from scratch, with real typographic hierarchy and formatted dates and times ("Sat 14 March 2027", "7.30pm").
- **Document settings:** page format, orientation, bleed, safe margin and DPI are now user settings, and there's a print PDF with crop marks.

## Repository layout
| Path | Contents |
|---|---|
| `app/` | The deployed application |
| `tests/` | pytest suite. `tests/e2e/` holds the Playwright FYP test-case run, the renderer accessibility check and a stub LLM. `tests/eval/` holds the live conversation eval |
| `legacy/` | The FYP source exactly as submitted (read-only reference) |
| `docs/` | Project context, legacy audit, assessment, evolution plan, roadmap, progress log |
