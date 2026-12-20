# Refactor and improvement roadmap (draft)

This is a starting proposal to discuss before development begins. The decisions marked **[decide]** are still open.

## Guiding principles (kept from the FYP)
- The LLM produces **structured data only**. Rendering is deterministic.
- Accessibility is **enforced in code**, never left to the model or the user.
- The co-design workflow is plan, then collect, then refine, but driven by explicit state rather than keyword heuristics.

## Phase 0: Foundations
- [ ] `git init`, a baseline commit containing `legacy/` untouched, then set up the new structure alongside it.
- [ ] **[decide]** Drop Wix. **Recommended.** Wix caused the iframe, postMessage and sandbox complexity, plus the dual frontend/backend code split. A standalone web app lets the renderer live in the same page as the chat.
- [ ] **[decide]** Frontend stack: React + TypeScript (Vite) is recommended. Plain TS is lighter but scales worse once there is an editor UI.
- [ ] Keep FastAPI for the backend, and pin all dependencies (`uv` or `pip-tools`).
- [ ] **[decide]** LLM provider. Put it behind a small `LLMClient` interface so it can be swapped. Use native structured output / tool-calling instead of regex JSON extraction.
- [ ] Config only via env vars and `.env` (git-ignored), with `.env.example` committed. No hard-coded origins.

## Phase 1: Make the core loop correct
- [ ] Define one **poster schema** (Pydantic, mirrored as TS types). Fields: title, description, date, time, location, organisation, CTA (text plus url/phone/email), template, palette, images, alt text, layout overrides.
- [ ] Make the **server-side session state machine** the authority over which phase the conversation is in. The client no longer guesses with regex.
- [ ] Add an **intent classification** step on each user turn: provide/correct details, change style, change layout, export, or off-topic.
  - This fixes TC-07, TC-08 and TC-09, and removes the "yes/gov" substring bug.
- [ ] Extract **only the changed fields** each turn, and merge them into state. Stop re-extracting the whole conversation. Preserve case.
- [ ] Make refine produce a **typed, validated op list** (for example `set_template`, `set_palette`, `set_font_scale(element, size)`, `toggle(element)`, `reorder(...)`), and apply it to the poster state. Rendering then happens from that state.
- [ ] Include all 6 templates everywhere, generated from one registry. This fixes TC-20.
- [ ] Complete CTA rendering, including email. This fixes TC-10.

## Phase 2: Accessibility and design quality
- [ ] Move the contrast logic into a tested module that runs on **every** palette change, including user-chosen colours.
  - Auto-adjust colours and tell the user what changed.
- [ ] Make the templates genuinely distinct in layout and typography, not just recoloured.
- [ ] Add a minimum font size, line-height and spacing rules (WCAG 1.4.4 and 1.4.12) and text-overflow handling for long descriptions.
- [ ] Generate alt text for any images.
- [ ] Add automated a11y checks (axe-core) to CI.

## Phase 3: Export and assets
- [ ] Export PNG **and print-ready PDF**: either client-side (`html-to-image`) or server-side (Playwright). **[decide]**
- [ ] Image and logo upload instead of URL proxying. If URL fetching is kept: allowlist schemes, block private IP ranges (SSRF), follow redirects, and cap the size.
- [ ] Remove the in-memory PNG store. Download directly in the browser, or use object storage if server-side.

## Phase 4: Quality and delivery
- [ ] pytest with a mocked LLM client: prompt contracts, merge logic, state machine, contrast maths.
- [ ] Vitest for the renderer and Playwright for end-to-end tests of the chat-to-poster-to-export flow.
- [ ] Structured logging and proper error responses (no bare `except:`).
- [ ] Docker, CI with GitHub Actions, then deployment. **[decide]** Hosting: one that avoids cold-start timeouts, or add a warm-up.
- [ ] Stream LLM output for perceived speed.

## Later
- Usability study with non-designers (the report's top evaluation gap).
- Saved projects and accounts, multi-page/size formats (A4, social media), speech input, multi-language support.
