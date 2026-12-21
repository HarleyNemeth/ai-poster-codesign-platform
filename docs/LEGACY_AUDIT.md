# Legacy code audit (FYP submission, April 2026)

Code reviewed: `legacy/` (an unmodified copy of the submitted source archive).
Test case IDs (TC-xx) refer to Appendix A/B of the dissertation report (kept locally, not published).

The report says the failures were "incomplete implementation rather than fundamental architectural flaws".
That holds up: almost every failed test traces back to a specific mismatch between the components.

## Root causes of the failed tests

| Test | Symptom in report | Actual root cause in code |
|---|---|---|
| TC-16, TC-08 | Refine and resize requests do nothing, but the user is told "updated" | The Wix page posts `{type:"applyLayoutOps"}` (`Wix_code/wix_frontend.page.js:177`). The renderer only handles `init`, `updatePoster` and `exportRequest` (`Backend/static/poster.js:246-248`). Nothing receives the layout ops. `applyRefinement()` exists in poster.js but is never called. |
| TC-16 | Refine returns no usable ops | `REFINE_PROMPT` (`Backend/main.py:114`) has no op schema: it just says "Return layout_ops". The model invents an arbitrary format each time. |
| TC-08, TC-09, TC-17 | Template and colour changes after planning are ignored | `detectRefineIntent` (`wix_frontend.page.js:123`) only matches words like *bigger/move/hide*. "Change to vibrant" or "make it blue" therefore goes to the **collect** branch. The collect prompt never outputs `template` or `colour_scheme`, so nothing changes. The `template=`/`colour_scheme=` hints injected by `PosterAPI.jsw` are ignored too. Contrast enforcement (TC-17) is never reached as a result. |
| TC-20 | The dark-mode template can never be selected | This is not prompt bias. `dark_mode` is missing from `TEMPLATES` in `main.py:58`, from `wix_frontend.page.js:9` and from the template regex in `PosterAPI.jsw:19`. The model is told it is not allowed. The renderer *does* support it (`poster.js:48,67`, `.template--dark` CSS). |
| TC-20 / bias towards government | The government template is over-selected | `main.py:194` substring-matches `"yes","agree","follow","government","gov"` against **all** user text merged together. Any description containing "follow", "agree" or even "gov…" forces the government template without calling the LLM. |
| TC-10 | The call to action never renders | `COLLECT_PROMPT` never asks for `call_to_action`, `cta_url` or `cta_phone`. The renderer also needs *both* CTA text and a URL/phone (`poster.js:225`). Email is not supported anywhere. |
| TC-07 | Gibberish input gives "Poster updated!" | The collect branch always prints "Poster updated with your details!" after merging, even when nothing was extracted. The frontend never checks for an empty result. |
| B: missing mode | Missing `mode` doesn't run plan | `main.py:194` runs before the LLM call. Merged conversation text containing "yes" or "follow" short-circuits plan mode. |
| B: `/img-proxy` | 502 for both valid and invalid URLs | A bare `except:` (`main.py:284`) turns every error into a 502. `httpx` doesn't follow redirects by default, so most CDN image URLs (which redirect) fail `raise_for_status()`. There is also **SSRF risk**: any `http(s)://` URL is fetched, including internal addresses. |

## Other defects found (not covered by the report's tests)

- **User text is lowercased before extraction** (`main.py:170`), so titles, names and locations lose their capitalisation on the poster.
- **The whole conversation is re-sent and re-extracted on every turn**, and all user messages are joined into one string. Corrections ("actually it's at 7pm") compete with the original value.
- **Dead health checks**: the frontend calls `/coach` (`wix_frontend.page.js:28`) and `PosterAPI.jsw` calls `/test` (`:100`). Neither endpoint exists, so both always 404. This was hidden by `.catch`.
- **Iframe handshake never completes**: the page waits for `boot`, `ready` and `updated` messages (`wix_frontend.page.js:55-62`), but poster.js never sends them. So `iframeIsReady`, the "Poster updated" status and the collect-phase tip never trigger.
- **AI "suggested_*" text improvements never happen**: the frontend maps `suggested_title` and similar fields (`:274-282`), but no prompt asks for them.
- **PNG export stores images in process memory** (`PNG_STORE`, `main.py:290`). It breaks with more than one worker or after a restart, and download works by redirecting the whole Wix page.
- **Bare `except:` clauses** (`main.py:138,284`) swallow errors. There's no logging anywhere in the backend.
- **Hard-coded origins and URLs** (Wix site, Azure host) are spread across 4 files.
- **The plan phase always asks the government question**, even after the user has answered it.
- **There are no automated tests in the repo.** The report says pytest wasn't practical because of the cloud LLM dependency. Mocking the LLM client fixes that.
- `azure-ai-inference==1.0.0b9` is a pinned beta, and every other dependency is unpinned.

## Why it's no longer running

- The Azure Web App (`fypapi-…germanywestcentral-01.azurewebsites.net`) is no longer serving. It is most likely stopped or deleted with the student subscription.
- The GitHub fine-grained token that authenticated GitHub Models has almost certainly expired.
  - The old token text file is kept only in `Documents/University/.../FYP` and must **not** be added to this repo.
- The LLM endpoint `https://models.inference.ai.azure.com` is the original GitHub Models endpoint. GitHub has since moved to `models.github.ai`. **Verify** whether the old one still works before relying on it. It will probably be replaced anyway (see the roadmap).
- The Wix free-plan site depends on all of the above. It is also the main source of the architectural constraints (iframe, postMessage, no custom JS).
