# Project context

**Origin:** BSc Computer Science final-year project (Nottingham Trent University, 2026).
The title was *"Accessible Poster Generation Through Conversational AI Co-Design"*, supervised by Dr Pratik Vyas.
The full report is in `docs/reference/` (the `.docx` original plus a plain-text extract for searching).

## The idea

Non-designers (charities, schools, clubs, small businesses, the public sector) need event posters that look good **and** meet WCAG 2.2 AA.
Existing tools don't fill that need:
- Canva and Adobe Express leave design decisions and accessibility checks to the user.
- Generative image tools produce flat pixels that can't be edited or checked.

The approach:
1. **Conversational co-design:** the user describes the event in plain language, and the AI drives the design decisions.
2. **Structured JSON, not images:** the LLM outputs structured data, which is rendered into deterministic HTML/CSS templates. Every element stays editable.
3. **Accessibility by construction:** the templates use pre-verified WCAG AA palettes, and the renderer enforces contrast (4.5:1 for normal text, 3:1 for large text).
4. **A three-phase workflow:** **plan** (choose template and palette, ask whether government/GOV.UK style applies), then **collect** (extract title, description, date, time and location, and ask for anything missing), then **refine** (natural-language layout and style changes).

Templates: government, modern, minimal, vibrant, corporate, dark mode.
Output: PNG via html2canvas.

## Legacy architecture (as submitted)

```
Wix page (chat UI, $w code) ──wix-fetch──> Wix backend PosterAPI.jsw ──HTTPS──> FastAPI on Azure Web App
      │                                                                          │  /generate  (LLM: gpt-4o-mini via GitHub Models)
      └── iframe: poster.html + poster.js (served by FastAPI) <──postMessage──┘  │  /img-proxy, /store-png, /dl/{fid}
```

- `legacy/Backend/main.py`: FastAPI app, the three system prompts, `/generate`, the image proxy, temporary PNG store.
- `legacy/Backend/static/poster.html|js`: the renderer. It has a CSS-grid layout, template classes, palettes, the contrast check and html2canvas export.
- `legacy/Wix_code/`: Wix page code and the backend web module. These were originally `.txt` files; they were renamed to `.js`/`.jsw` only for syntax highlighting.

## What worked (per report testing)
- Template inference.
- The government-template flow.
- Asking for missing fields.
- Full single-message extraction.
- PNG export.
- The pop-up-blocked and backend-down error messages.
- Mobile viewport.
- 0% errors at light concurrency (mean 4.7 s at 3 concurrent users).
- Cold-start timeouts (30 s+) were observed on the first request.

## What failed
Refine (layout, template and colour changes), CTA rendering, the dark-mode template, invalid-input handling, and the image proxy.
See `LEGACY_AUDIT.md` for the root cause of each.

## Report's own future-work list
1. Fix refine re-rendering.
2. Complete CTA rendering and add logo/image inclusion.
3. Balance template coverage, and make the templates genuinely different from each other.
4. Run a formal usability study with non-designers.
5. Stream responses to cut perceived latency.
6. Add speech-to-text, multi-language support and better mobile support.

## Status (Dec 2026)
**Offline and not runnable as-is.** The Azure app, the GitHub token and probably the LLM endpoint are gone, and it depends on a specific Wix site.
This repo is the starting point for a refactor into a standalone, maintainable platform.
