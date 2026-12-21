# AI Co-Design Event Poster Assistant

A conversational AI web app that helps non-designers create **accessible (WCAG 2.2 AA) event posters** through natural-language co-design.

> **🚧 Refactor and evolution in progress**
> This repository is an active refactor and evolution of my BSc dissertation project, *"Accessible Poster Generation Through Conversational AI Co-Design"* (NTU, 2026). It's being re-architected to modern engineering standards, extended with new features, and taken toward production use at a commercial print studio.
> The goal is print-ready co-design for menus, posters, flyers and banners. See [`docs/EVOLUTION_PLAN.md`](docs/EVOLUTION_PLAN.md) and [`docs/ROADMAP.md`](docs/ROADMAP.md).

**Live prototype:** https://ai-poster-codesign.onrender.com (the free tier sleeps when idle, so the first load can take about a minute)

## How it works
1. **Plan:** describe your event. The AI picks one of six templates (government, modern, minimal, vibrant, corporate, dark mode) and a WCAG-safe palette.
2. **Government check:** opt in to GOV.UK-style design if it's an official notice.
3. **Collect:** give the details (title, description, date, time, location, plus an optional call to action). The assistant asks for anything missing.
4. **Export:** download the poster as an A4 PNG at about 288 DPI.

The LLM only returns structured JSON. The poster is rendered deterministically from HTML/CSS templates, with contrast enforced in code.

## Stack (100% free tier)
| Part | Technology |
|---|---|
| Backend + static UI | FastAPI (`app/main.py`), served by uvicorn |
| Frontend | Plain HTML/CSS/JS chat (`app/static/index.html`, `chat.js`) plus the poster renderer in an iframe (`poster.html`, `poster.js`, html2canvas) |
| LLM | A provider router over OpenAI-compatible endpoints. **Open-weight models come first** (gpt-oss / Qwen3 via the Groq, Cloudflare Workers AI or OpenRouter free tiers, or self-hosted Ollama), with Google Gemini's free tier as a fallback. A model that hits its quota is skipped for a cooldown. GitHub Models, used by the FYP, was retired in July 2026. |
| Hosting | Render free web service (`render.yaml`) |
| CI/CD | GitHub Actions runs pytest. Render auto-deploys `main` only after the checks pass |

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

## Known limitations (to be addressed in Phase 2)
- **Refine is not working yet:** layout, template and colour changes after the poster is generated (test cases TC-08, TC-09, TC-16 and TC-17) still don't apply. See `docs/LEGACY_AUDIT.md`.
- **Little template variety:** the templates differ only a little from one another.
- **Not print-ready yet:** the export is an RGB PNG. A vector PDF with bleed, crop marks and CMYK is milestone M3.
- **Image URLs only:** logos and hero images can only be added by URL, there's no upload.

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

## Repository layout
| Path | Contents |
|---|---|
| `app/` | The deployed application |
| `tests/` | pytest suite; `tests/e2e/` holds the Playwright FYP test-case run and the renderer accessibility check |
| `legacy/` | The FYP source exactly as submitted (read-only reference) |
| `docs/` | Project context, legacy audit, assessment, evolution plan, roadmap, progress log |
