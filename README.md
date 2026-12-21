# AI Co-Design Event Poster Assistant

A conversational AI web app that helps non-designers create **accessible (WCAG 2.2 AA) event posters** through natural-language co-design.

This is a refactor and continuation of Harley Nemeth's BSc final-year project, *"Accessible Poster Generation Through Conversational AI Co-Design"* (NTU, 2026).

**Live prototype:** _URL added after the first Render deploy_

## How it works
1. **Plan:** describe your event. The AI picks one of six templates (government, modern, minimal, vibrant, corporate, dark mode) and a WCAG-safe palette.
2. **Government check:** opt in to GOV.UK-style design if it's an official notice.
3. **Collect:** give the details (title, description, date, time, location, plus an optional call to action). The assistant asks for anything missing.
4. **Export:** download the poster as a PNG.

The LLM only returns structured JSON. The poster is rendered deterministically from HTML/CSS templates, with contrast enforced in code.

## Stack (100% free tier)
| Part | Technology |
|---|---|
| Backend + static UI | FastAPI (`app/main.py`), served by uvicorn |
| Frontend | Plain HTML/CSS/JS chat (`app/static/index.html`, `chat.js`) plus the poster renderer in an iframe (`poster.html`, `poster.js`, html2canvas) |
| LLM | Any OpenAI-compatible provider. Default is Google Gemini (free tier) with `gemini-flash-lite-latest`, and a fallback chain of other Gemini models (free quotas are per model). GitHub Models, used by the FYP, was retired by GitHub in July 2026. |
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
- **AI quota:** the Gemini free tier is rate-limited and can be slow at busy times per minute and per day. When the limit is hit, users see a "please wait" message.

## Known limitations (to be addressed in Phase 2)
- **Refine is not working yet:** layout, template and colour changes after the poster is generated (test cases TC-08, TC-09, TC-16 and TC-17) still don't apply. See `docs/LEGACY_AUDIT.md`.
- **Little template variety:** the templates differ only a little from one another.
- **Image URLs only:** logos and hero images can only be added by URL, there's no upload.

## What changed from the FYP code (`legacy/` → `app/`)
- **Wix replaced:** the chat is now a plain web page served by the same backend, so there's one URL and no cross-origin iframe problems.
- **New LLM endpoint:** it moved to `models.github.ai`, and all configuration now comes from environment variables. There's a `/health` endpoint, and rate limits are handled.
- **Quick-win fixes:**
  - `dark_mode` can now be selected (TC-20).
  - User capitalisation is preserved.
  - The "gov/yes/follow" keyword trap is removed.
  - CTA fields are collected and rendered, including URL, phone and email (TC-10).
  - Missing fields are listed individually.
  - Messages are honest: no "updated" when nothing changed (TC-07).
  - The image proxy follows redirects and is protected against SSRF.
- **Direct download:** PNGs download directly in the browser, so pop-ups aren't needed.
- **Tests:** there's now an automated pytest suite (`tests/`) with the LLM mocked.

## Repository layout
| Path | Contents |
|---|---|
| `app/` | The deployed application |
| `tests/` | pytest suite |
| `legacy/` | The FYP source exactly as submitted (read-only reference) |
| `docs/` | Project context, legacy audit, roadmap |
