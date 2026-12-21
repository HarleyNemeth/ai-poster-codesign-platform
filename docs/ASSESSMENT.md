# Assessment of the live prototype (20 Dec 2026)

Target: https://ai-poster-codesign.onrender.com (commit "Deployable prototype…").

**Method:**
- API probes against the live site.
- An automated browser run (Playwright, Chromium) of the FYP manual test cases from Appendix A, using a deterministic stub LLM (`tests/e2e/`). This isolates the UI and renderer from model quality.
- Visual review of the rendered posters, plus WCAG contrast calculations.

## 1. Blocker: the AI was dead on the live site
Every `/generate` call returned **502 "LLM returned invalid JSON"** in under 1 second.

**Root cause:** GitHub Models, the free LLM service the FYP was built on, was **fully retired by GitHub on 30 July 2026**. The endpoint still answers `200 text/plain "OK"` to any request, with no model behind it.

**Fix:**
- The backend now uses a provider-agnostic OpenAI-compatible client (`OpenAICompatClient` in `app/main.py`), and the Azure SDK has been removed.
- The default provider is now **Google Gemini** (free tier, no card), with `gemini-helium` and an automatic fallback to `gemini-flash-lite-latest` on timeouts or overload. (Groq sign-up failed for the user.)
- Configuration is through `LLM_API_KEY`, `LLM_ENDPOINT` and `MODEL_NAME`.
- Unexpected non-JSON provider responses are now logged explicitly.

## 2. FYP test cases: UI and renderer pipeline (stub LLM)
| TC | Scenario | FYP result | Now | Notes |
|---|---|---|---|---|
| 01 | Template suggestion | PASS | **PASS** | |
| 02 | Government template | PASS | **PASS** | The government layout's sidebar never shows, see R3 |
| 03 | Missing information | PASS | **PASS** | Partial details now appear on the poster live |
| 04 | PNG export | PASS | **PASS** | Downloads directly, no pop-up needed (TC-05 is now obsolete) |
| 06 | Full poster | PASS | **PASS** | Capitalisation preserved |
| 07 | Invalid input | FAIL | **PASS** | Now replies honestly instead of claiming an update |
| 08 | Template change after generation | FAIL | **FAIL** | Deferred: message routed to collect, nothing changes |
| 09 | Colour scheme change | FAIL | **FAIL** | Deferred: same as 08 |
| 10 | CTA rendered | FAIL | **PASS** | URL, phone and email supported |
| 11 | No CTA when none given | PASS | **PASS** | |
| 13 | Rapid input | PASS | **PASS** | |
| 16 | Resize element | FAIL | **FAIL** | Deferred: renderer ignores `applyLayoutOps` |
| 17 | Low-contrast colour request | FAIL | **FAIL** | Deferred: depends on 09 |
| 19 | Mobile viewport | PASS | **PARTIAL** | The page has no overflow, but **the poster is clipped inside the iframe**, see R4 |
| 20 | All templates reachable | FAIL | **PASS** | Dark mode now selectable |

TC-12 (live update), TC-14 (refresh resets) and TC-15 (backend down) behave as before.

### Real model (Gemini `gemini-flash-lite-latest`, run locally): 16/19
The same pass/fail pattern as the stub run. Natural-sentence input worked well.

**What worked:**
- Correct template choices:
  - coding workshop → modern
  - council consultation → government
  - hospice quiz night → minimal
  - online gaming → dark mode
- Accurate field extraction from free text, including a booking email.
- Only the genuinely missing fields were listed.
- No invented values were observed.
- Typical latency was about 2 seconds per turn.

**Weaknesses:**
- Dates are kept as the user typed them ("Friday", "14 March 2027"). They aren't normalised or checked.
- Call-to-action text can be weak ("book via email").

### Free-tier quota findings (Gemini)
- Quotas are **per model, per day**. `gemini-helium` allows only **20 requests/day**, and two test runs exhausted it.
- **Mitigation:** the backend now tries a chain of models (`LLM_FALLBACK_MODELS`) and moves to the next on 429, timeout or 5xx. Each model has its own quota, so the chain multiplies the daily capacity.
- Exact per-model limits are shown at https://aistudio.google.com/rate-limit.
- One poster session uses about 4–6 requests.

## 3. New defects found (renderer and UX)
These defects undermine the core promise that the system produces accessible, effective posters.

| ID | Severity | Defect | Evidence |
|---|---|---|---|
| R1 | **High (a11y)** | **Dark-mode labels are invisible**: "Date / Time / Location" are `#333` on `#222`, a ratio of **1.26:1**. WCAG AA needs 4.5:1. | Contrast calculation, screenshot |
| R2 | **High (a11y)** | **Vibrant title is black on red** (3.89:1). The renderer's inline `title.style.color` overrides the template's white text (4.86:1). The **3.88:1 "pass" in the FYP report was this bug.** | Contrast calculation |
| R3 | High | **The government layout never appears on desktop.** The iframe is about 775px wide, so the `max-width: 840px` media query always collapses the 240px brand column. | Screenshot |
| R4 | High | **Mobile: poster content clipped.** The poster doesn't scale to the iframe; the 3-column meta grid truncates ("Nottingh…"). | Mobile screenshot |
| R5 | High (design) | **Layout stretches to fill an 820px minimum height.** Grid rows spread out, leaving large empty gaps, tall empty meta boxes and a giant CTA button. It looks like a web card, not a poster, and has no print aspect ratio (A4/A3). | Screenshots |
| R6 | Medium | Empty brand bar (rule plus white space) when there's no organisation. Vibrant always shows a placeholder "Important information" banner with no content. | Screenshots |
| R7 | Medium | The templates are barely distinct. Four of six are a white card with the same stacked layout. | Visual review |
| R8 | Low | The "Great! Now add the event details…" tip appears *after* details are already added, because it fires on the renderer's first `updated` event. | Chat transcript |
| R9 | Low | Contrast enforcement checks only body/title against the palette background, not the template CSS colours (labels, banners, meta boxes). This is why R1 and R2 were missed. | Code: `poster.js ensureContrast` |

## 4. Fitness for purpose (as a user trying to make a poster)
- **Works:** describe the event, then get a sensible template, then answer a few questions, then download a clean, legible PNG. This takes 4–5 messages, and conversational extraction is a genuine strength.
- **Falls short:**
  - The output reads as a web info card. There's no imagery, decoration or poster proportions, and very little visual hierarchy beyond the title.
  - You can't adjust anything once it's generated: no refine, no manual edit, no undo.
  - Two of the six templates have accessibility failures (R1, R2), which contradicts the product's core accessibility guarantee.
  - Free-tier cold starts (about 1 minute) and AI quotas limit real use.

## 5. Recommended next actions
1. **Now (to restore function):** push the Gemini switch, set `LLM_API_KEY` and the model chain in Render, then run the E2E suite against the live URL.
2. **Short fix batch (small, high-value):** R1–R6 and R8.
3. **Phase 2 requirements:**
   - refine (TC-08/09/16/17);
   - a real poster canvas (print sizes, imagery);
   - distinct templates;
   - contrast enforcement over every rendered colour pair (R9);
   - a manual edit fallback.

## 6. Live verification (21 Dec 2026, commit `d9c2226`, Gemini `gemini-flash-lite-latest`)
**Verdict: the deployment is successful.** The prototype works end to end on https://ai-poster-codesign.onrender.com.

The first deploy reported `llm_configured: false` because the Render env vars had been saved without a redeploy. A manual deploy fixed it.

### Browser suite on the live site: 16/19, identical to the local run
- **Pass:**
  - TC-01, 02, 03, 04, 06, 07, 10, 11, 13, 19 (page level), 20
  - page load and greeting (3.4 s, warm)
  - capitalisation preserved
  - no JS errors
- **Fail:** TC-08, 09, 16. Refine was deferred as planned.

### API tests from Appendix B on the live site: all pass
| Endpoint / case | FYP | Live now |
|---|---|---|
| `/generate` plan, collect, refine | PASS | PASS (0.9–2.7 s) |
| `/generate` missing mode → plan | **FAIL** | **PASS** |
| `/store-png` valid / invalid | PASS / PASS | PASS (200) / PASS (400) |
| `/dl/{fid}` valid, then reused | PASS / PASS | PASS (200) / PASS (404, single use) |
| `/img-proxy` valid image | **FAIL** (502) | **PASS** (200) |
| `/img-proxy` invalid URL | 502 (marked as a pass) | **PASS** (400) |
| `/img-proxy` private IP (SSRF) | not tested | **PASS** (400, blocked) |
| `/poster.html` | PASS | PASS |

### New evidence from the live run
- **Why refine fails:** `/generate` in refine mode returned `{"op":"update","selector":"title","value":{"style":{"fontSize":"larger"}}}`. That's a made-up shape, with no `layout_ops` key. The prompt defines no schema, so the UI finds no ops and says "No layout change needed".
- **TC-08/09:** "change the template to vibrant" and colour requests are routed to *collect* and answered with "couldn't find any new event details". These requests have no route at all.
- **Questionable template choice:** "Charity bake sale" → **vibrant**. That template's "Important information" alert banner and red title box make a bake sale look like an emergency notice. This reinforces R6 and R7.
- **Not re-verified this run:** cold-start behaviour after 15 minutes idle. The page's wake-up handling was verified locally.
