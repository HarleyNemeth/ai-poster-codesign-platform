# AI Poster Co-Designer

A conversational design tool for print. Describe an event, a menu or a banner in plain English. The assistant builds an editable, accessible design, takes your changes, and produces a print-ready CMYK PDF.

[![CI](https://github.com/HarleyNemeth/ai-poster-codesign-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/HarleyNemeth/ai-poster-codesign-platform/actions/workflows/ci.yml)

**Live application:** https://ai-poster-codesign.onrender.com

It's hosted on a free tier that sleeps when idle, so the first visit can take up to a minute to wake.

This project began as my BSc Computer Science dissertation (Nottingham Trent University, 2026). Since then I have been rebuilding and extending it into a tool for working designers. It is being developed with a graphic design company as its first intended user.

![The editor: a conversation on the left, the live design on the right, with the title selected](docs/images/editor.png)

| Rebuilding a flat reference image as an editable design | The print-ready PDF |
|---|---|
| ![A flat AI-style poster next to the editable design rebuilt from it](docs/images/import.png) | ![Page one of the exported CMYK PDF, with bleed, crop marks and a slug line](docs/images/print.png) |

The images are produced by `tests/e2e/make_screenshots.py` from the running application.

---

## Contents

1. [Overview](#1-overview)
2. [The dissertation](#2-the-dissertation)
3. [Continued development](#3-continued-development)
4. [How it compares to existing tools](#4-how-it-compares-to-existing-tools)
5. [Architecture](#5-architecture)
6. [Technology and licences](#6-technology-and-licences)
7. [Testing and quality](#7-testing-and-quality)
8. [Skills demonstrated](#8-skills-demonstrated)
9. [How it was built](#9-how-it-was-built)
10. [Known limitations](#10-known-limitations)
11. [Roadmap](#11-roadmap)
12. [Running locally](#12-running-locally)
13. [Repository layout and documentation](#13-repository-layout-and-documentation)

---

## 1. Overview

**Who it is for:**
- people without design training who need a clear, accessible poster or menu;
- designers who want a faster way to turn a client's brief, or a client's AI-generated mock-up, into a file a printer will accept.

**What it does:**
- **Co-design by conversation.** Describe the job in any order ("Jazz night at The Lamp, Friday 8pm, tickets at lamp.example.com"), then ask for changes:
  - "move the title to the top";
  - "make this red";
  - "add a FREE ENTRY sticker";
  - "try two columns".
- **Every element stays editable.** The language model never draws pixels. It returns structured operations, which the server validates and applies to a design document. You can also click, drag and double-click to edit directly, with undo and redo.
- **Menus as well as posters.** Sections, items, prices with dot leaders, dietary tags and a legend. Prices are never invented.
- **Rebuild a reference image as an editable design.** Clients increasingly bring AI-generated mock-ups. The importer reads the text, removes it cleanly from the background, and rebuilds the design as separate, editable pieces. All image processing happens in the browser.
- **Print-ready output.** Vector text with embedded fonts, CMYK (FOGRA39) with PDF/X-4 structure, bleed, crop marks, and a preflight check you can run by asking "is it ready to print?".
- **Accessibility enforced in code.** Every text and background pair is checked against WCAG 2.2 AA after every change, and corrected if it fails.

---

## 2. The dissertation

*"Accessible Poster Generation Through Conversational AI Co-Design"*. BSc Computer Science, Nottingham Trent University, 2026. Supervised by Dr Pratik Vyas.

### 2.1 The problem
- **Posters are still the main way small organisations promote events.** Schools, clubs, charities, local businesses and public bodies all rely on them.
- **Good poster design takes specialist knowledge:** typography, colour, layout and information hierarchy.
- **Public communication increasingly has to meet accessibility standards.** WCAG 2.2 AA sets minimum contrast and readability so that people with visual impairments or colour-vision deficiencies aren't excluded.

**The gap found in the literature review** (Canva, Adobe Express, Microsoft Word, and generative image tools such as Adobe Firefly):
- Template tools lower the effort, but still leave design decisions and accessibility checking to the user.
- Generative image tools produce fixed pixels. They can't be edited after generation, so accessibility can't be enforced.
- No existing tool combined natural-language interaction, structured and editable output, and built-in accessibility enforcement.

### 2.2 The approach
1. **Conversational co-design.** The user describes the event in plain language and the AI makes the design decisions. The project draws on research into AI as a co-creator rather than a one-shot generator (Vinci, an early automated poster design system; Tang et al.).
2. **Structured output, not images.** The model returns JSON, such as the template choice and event fields. A deterministic HTML/CSS renderer turns that JSON into the poster, so every element remains real, editable text.
3. **Accessibility by construction.** Templates use pre-verified WCAG AA palettes, and the renderer enforces 4.5:1 contrast for body text and 3:1 for large text.
4. **A three-phase workflow:**
   - **plan:** infer a template from the event, and ask whether GOV.UK-style guidance applies;
   - **collect:** extract the title, date, time, location and call to action, and ask for anything missing;
   - **refine:** natural-language changes to the layout and style.

### 2.3 Architecture and tools
| Part | Technology |
|---|---|
| Conversational front end | Wix site with Velo page code, and a backend web module (`legacy/Wix_code/`) |
| API | Python FastAPI on Microsoft Azure Web App (`legacy/Backend/main.py`) |
| Language model | GPT-4o mini through GitHub Models, with a fine-grained token |
| Poster renderer | HTML/CSS/JavaScript in an isolated iframe, driven through `postMessage`; six templates (modern, minimal, vibrant, corporate, government, dark mode) |
| Export | PNG via html2canvas |
| Evaluation | Postman and Apache JMeter (API and load), 20 structured manual test cases, AccessScan and the WebAIM contrast checker |

**How the architecture got there:**
- Rendering inside Wix was blocked by its script restrictions, which led to the isolated iframe renderer.
- Three other ways of running the model were tried and abandoned for hardware, cost or platform reasons:
  - running a model locally (not enough GPU memory);
  - fine-tuning a Hugging Face model on Google Colab (it hallucinated);
  - paid APIs.

### 2.4 Results
**Worked:**
- template inference;
- the government-style flow;
- asking for missing fields;
- extracting everything from a single message;
- PNG export;
- the mobile layout.

Under concurrent load the API had a 0% error rate, with a mean response time of 4.7 s at three users.

**Failed:**
- refine (template, colour and size changes didn't re-render);
- call-to-action rendering;
- reaching the dark-mode template.

The report concluded these were incomplete implementation rather than architectural flaws. Its future-work list asked for:
- working refinement;
- logos and images;
- more distinct templates;
- a usability study;
- streaming.

### 2.5 What I learned
- **Full-stack delivery under platform constraints:**
  - integrating custom code into a commercial site builder;
  - cross-origin communication with `postMessage`;
  - CORS, environment-based configuration;
  - cloud deployment.
- **The practical economics of AI applications:** GPU memory limits, the failure of naive fine-tuning, rate limits, and the difficulty of building something reliable without paid APIs.
- **Accessibility engineering beyond the guidelines:** measuring contrast, ARIA in a generated document, and testing with real tools.
- **Planning and evaluating a solo project:** a Gantt plan, supervisor reviews, structured test cases and critical reporting of failures.

The code exactly as submitted is preserved, unmodified, in [`legacy/`](legacy/). The first working redeployment of it is tagged [`v0.1-prototype`](https://github.com/HarleyNemeth/ai-poster-codesign-platform/tree/v0.1-prototype). Both are the baselines everything since is measured against.

---

## 3. Continued development

### 3.1 Why continue
After submission the prototype stopped working: GitHub Models, the free service it depended on, was retired in July 2026. Rebuilding it was a chance to:
- fix every failure the report identified;
- meet the report's future-work list;
- turn a dissertation prototype into a tool a print studio could use.

That last goal adds requirements the dissertation scoped out:
- menus and banners as well as posters;
- importing client references;
- CMYK print output.

**Constraints:**
- **Free to run and host.**
- **Open-weight language models by default.** Proprietary models are optional fallbacks only.
- **Commercial-safe licences only.**
- **The language model outputs structure, never pixels.** This principle from the dissertation still holds.

### 3.2 What changed
| | Dissertation (2026) | Now |
|---|---|---|
| Availability | Offline: the Azure app and the model service are gone | Public, free hosting on Render, deployed automatically after CI passes |
| Language model | One proprietary model behind one token | A provider router with open-weight models first (gpt-oss and Qwen on Groq and Cloudflare Workers AI), then Gemini. Quota cooldowns, failover, and per-client and global budgets |
| Conversation | Fixed plan, collect and refine phases | One grounded turn per message: relative dates, corrections, content and style together, answers to its own questions |
| Refinement | Failed (TC-08, 09, 16) | Typed, validated, undoable operations on element ids: place, align, size, colour, font, effects, rotate, layer, lock, add, remove |
| Editing | Chat only | Chat plus click-to-select ("make *this* bigger"), drag, inline text editing, keyboard nudge, undo and redo |
| Design range | Six CSS variants of one poster | 10 poster and 4 menu designs, 12 layouts, 20 palettes and 20 type pairings over 25 open-licence fonts. Any page size from A6 to a 3 m banner |
| Content types | Single-page event posters | Posters, flyers, banners and menus with prices, dietary tags and leaders |
| Input | Text | Text, plus reference images rebuilt as editable designs |
| Output | RGB PNG at screen resolution | Vector-text PDF with CMYK FOGRA39 and PDF/X-4 structure, bleed and crop marks. A preflight report. PNG proofs |
| Accessibility | Checked on title and body | Every text pair, against its real backdrop (gradients, images, shapes), after every change. Also checked again in preflight against the printed pixels |
| Front end | Wix | A standalone page served by the same API, in an editorial interface |
| Testing | Manual test cases, Postman, JMeter | 110 unit tests, five browser suites in CI, a live conversation evaluation and an import-quality benchmark (section 7) |
| Engineering record | Report | Architecture Decision Records, a progress log with evidence, a changelog and a roadmap |

**Against the dissertation's own test cases:**
- the failures it reported (refinement, the call to action, dark mode, invalid input) are fixed;
- the full set now runs automatically in a real browser, and passes 21/21 against both a deterministic stub model and the live open-weight model.

### 3.3 Feature highlights

**Conversation engine** ([ADR-002](docs/adr/002-conversation-engine.md)):
- Each message is one model call, which returns a change set.
- The server then:
  - validates every field (ISO dates, 24-hour times, length limits, colours);
  - rejects links, emails, phone numbers and prices the user never typed;
  - merges the change and writes the reply itself, so it never claims a change it didn't make.
- Unambiguous commands are handled in code without spending model quota: undo, redo, help, "is it ready to print?", and colour changes on a selected element.

**Design catalogue and operations** ([ADR-003](docs/adr/003-design-document-and-catalogue.md)):
- The design is a JSON document: content fields, a preset, layout, palette and type pairing, and per-element overrides.
- Each of these can be changed on its own ("use the forest palette", "set the title in Playfair Display").
- Model output is converted into validated operations against this catalogue.

**Reference image import** ([ADR-004](docs/adr/004-reference-image-import.md)). This runs entirely in the browser using ONNX models through WebAssembly:
1. **Detecting text:** PaddleOCR PP-OCRv5 finds every line of text, including script and display lettering, and Tesseract reads it.
2. **Masking:** each letter is masked together with its glow or shadow.
3. **Rebuilding the background:**
   - flat artwork is filled exactly, so edges stay crisp;
   - textured areas are inpainted by MI-GAN;
   - neighbouring letters can't be copied back into the gap.
4. **Plates and stickers:** buttons, labels and round stickers come back as editable filled text or rotated badges.
5. **Unreadable lettering:** decorative lettering it can't read is kept as a cut-out picture until the user types the words.
6. **Labelling:** only the text and its positions go to the server, where the language model labels the roles (title, date, venue, button). The original image is kept so the user can compare.

**Print pipeline** ([ADR-005](docs/adr/005-print-pipeline.md)):
1. **Snapshot:** the browser reports each word's position, baseline, font and colour. It then renders the rest of the design as artwork with that text knocked out.
2. **Typesetting:** the server sets those words as embedded vector text on top of the artwork (ReportLab), sized so each word matches the browser's width.
3. **Colour:** it converts colour to CMYK FOGRA39 (LittleCMS). Black text is printed in 100% K only, so small type isn't blurred by misregistration.
4. **File structure:** it adds the PDF/X-4 output intent, metadata and page boxes (pikepdf), plus crop marks in the registration colour.

**Preflight** checks the following, in printing terms:
- bleed;
- the effective resolution of every picture against a size-dependent target;
- minimum type size;
- the trim and safe zone;
- contrast against the real pixels behind each word;
- total ink coverage.

---

## 4. How it compares to existing tools

Current design tools have well-documented weaknesses for print work (see the research section of [`docs/EVOLUTION_PLAN.md`](docs/EVOLUTION_PLAN.md)). This project is built around them.

| Limitation in existing tools | Typical tools | How this project addresses it |
|---|---|---|
| Generated text is garbled or wrong (dates, prices, names) | Generative image models | Text is never generated as pixels. It's real text taken from what the user typed, and prices and links are checked against the user's own words. |
| Output is one flattened image; a small change means regenerating everything | Generative image models | Every element is a separate object in a design document. Changes are scoped operations that leave everything else untouched. |
| Resolution is around 1024 px, under 60 dpi on a poster | Generative image models | Text is vector at any size. Artwork is rendered at the export resolution, and preflight checks each picture's effective dpi. |
| No bleed, trim or safe zone | Generative image models, general-purpose editors | Page geometry in millimetres, bleed, safe zone, crop marks, and TrimBox/BleedBox in the PDF. |
| RGB only; CMYK and print profiles behind paid plans | Generative image models, consumer design platforms | CMYK FOGRA39 with an embedded output intent and K-only black text, free. |
| Design and accessibility decisions are left to the user | Template platforms | The assistant makes and explains the design decisions. Contrast is enforced in code on every change. |
| Template tools need menus, panels and design vocabulary | Template platforms | Every tool is reachable by asking in plain language. Direct manipulation is still there when it's quicker. |
| AI reference images can't be edited | All of the above | They're decomposed into editable text, plates, badges and objects, with the text cleaned out of the background. |
| Layer-decomposition research models need large GPUs | Research models such as Qwen-Image-Layered (20B) | Detection and inpainting models of about 33 MB run in the user's browser. That costs nothing to host and keeps client images private. |

This project does not replace a professional design suite. Its aim is the gap between them: plain-language co-design that produces files a printer will accept.

---

## 5. Architecture

```
 Browser                                                         Server (FastAPI, Render free tier)
 +------------------------------------------+                    +--------------------------------------+
 | Chat UI (chat.js)                        |  POST /chat        | assistant.py   prompt, grounding,    |
 |  - design document, undo/redo history    |------------------->|                merge, reply          |
 |  - selection, uploads (IndexedDB)        |<-------------------| design_ops.py  typed operations,     |
 |                                          |  updated document  |                catalogue validation  |
 | Renderer iframe (poster.js, catalog.json)|                    | LLM router     Groq > Cloudflare >   |
 |  - deterministic HTML/CSS from the doc   |                    |                OpenRouter > Ollama > |
 |  - contrast enforcement, drag, edit      |                    |                Gemini > custom       |
 |  - print snapshot: text runs + artwork   |  POST /print/pdf   |                                      |
 |                                          |------------------->| print_pdf.py   ReportLab, pikepdf,   |
 |                                          |<-------------------|                LittleCMS (CMYK)      |
 | Importer (importer.js, WebAssembly)      |  PDF + preflight   | preflight.py   print checks          |
 |  - PP-OCRv5 detector, Tesseract, MI-GAN  |                    |                                      |
 |  - only text and positions leave         |  POST /import/     |                                      |
 |    the browser                           |  analyse           |                                      |
 |                                          |------------------->| role labelling -> design document    |
 +------------------------------------------+                    +--------------------------------------+
```

**Design principles:**
- **The model proposes, the code decides.** Every model output is parsed, validated, grounded in the user's own words, and applied by deterministic code.
- **One renderer.** The browser renders the design for editing, and the same rendering is the source of the print snapshot, so the PDF matches the screen.
- **Push heavy work to where it's free.** Image models run in the user's browser. The server stays small enough for a 512 MB free instance.
- **Degrade, don't fail.** Providers fail over; if the vector PDF can't be built, the browser makes a raster PDF; if a model can't load, the importer uses a simpler fallback.

**Decisions are recorded as ADRs:**
1. [Provider router](docs/adr/001-llm-provider-router.md)
2. [Conversation engine](docs/adr/002-conversation-engine.md)
3. [Design document and catalogue](docs/adr/003-design-document-and-catalogue.md)
4. [Reference image import](docs/adr/004-reference-image-import.md)
5. [Print pipeline](docs/adr/005-print-pipeline.md)

---

## 6. Technology and licences

| Area | Technology |
|---|---|
| Backend | Python 3.13, FastAPI, Pydantic, httpx, uvicorn |
| Language models | Any OpenAI-compatible endpoint. By default: open-weight gpt-oss and Qwen3 (Apache-2.0) via Groq, Cloudflare Workers AI or OpenRouter free tiers, or self-hosted Ollama; Google Gemini as a fallback |
| Front end | Plain HTML, CSS and JavaScript (no build step); Cormorant Garamond and Inter |
| Rendering and export | html2canvas (MIT), jsPDF (MIT, raster fallback), qrcode-generator (MIT), Google Fonts (OFL / Apache-2.0) |
| In-browser vision | onnxruntime-web (MIT), PaddleOCR PP-OCRv5 detector (Apache-2.0), MI-GAN inpainting (MIT), Tesseract.js (Apache-2.0) |
| Print | ReportLab (BSD), pikepdf (MPL-2.0), Pillow with LittleCMS (MIT-style), NumPy (BSD), FOGRA39 and sRGB ICC profiles ([licence notes](app/icc/README.md)) |
| Testing | pytest, Playwright (Chromium), pypdf |
| Delivery | GitHub Actions, Render Blueprint (`render.yaml`) with deploy-after-checks |

**Licence policy:** dependencies must be under commercial-safe licences (Apache, MIT, BSD, MPL or OFL). Ghostscript (AGPL), non-commercial models and paid APIs were deliberately avoided, and each decision record notes the alternatives that were rejected and why.

---

## 7. Testing and quality

| Suite | What it covers | Runs in |
|---|---|---|
| `tests/` (pytest, 110 tests) | Provider routing and failover, rate limits, image-proxy defences, the conversation engine, grounding rules, design operations, menus, import rebuild, PDF/X-4 structure, CMYK conversion, font embedding, preflight rules | CI |
| `tests/e2e/check_renderer.py` | WCAG contrast on every text pair, overflow, mobile, print-resolution export, for every template and several page formats | CI |
| `tests/e2e/check_designs.py` | Every preset (posters and menus) on A4 and a 3 m banner, plus feature cases | CI |
| `tests/e2e/run_e2e.py` (21 checks) | The dissertation's manual test cases, automated in a real browser | CI (stub model), live (real model) |
| `tests/e2e/run_codesign.py` (20 checks) | Layout by chat, select and "make this bigger", drag, inline edit, undo and redo, menus, image import, persistence, PDF | CI and live |
| `tests/e2e/check_print.py` (11 checks) | Downloads real PDFs and checks the PDF/X-4 structure, page boxes, CMYK artwork, embedded fonts, searchable text, knocked-out text, effects fallback, chat preflight and the raster fallback | CI and live |
| `tests/eval/` (39 scenarios, 89 checks) | Multi-turn conversations scored against real models | Live, on demand |
| `tests/e2e/import_bench.py` | Import quality: word recall and background clean-up error against ground-truth clean renders | On demand |

The model is replaced by a deterministic stub in CI (`tests/e2e/fake_llm.py`), so the browser suites test the product rather than model variance. The same suites then run against the live site and the real model after each deployment.

**Results on the live deployment (December 2026):**
- dissertation test cases: 21/21;
- co-design: 20/20;
- print: 11/11;
- conversation evaluation: 88/89 (the miss was an outdated check, since corrected).

Full evidence is in [`docs/PROGRESS.md`](docs/PROGRESS.md).

**Import benchmark (version 1 to version 2):**

| Design | Words found | Clean-up error where the text was |
|---|---|---|
| Sunset illustration | 77% → 100% | 76 → 3 |
| Festival graphic with sticker | 78% → 100% | 62 → 5 |
| Neon script on texture | 73% → 93% | 81 → 23 |

---

## 8. Skills demonstrated

- **Software architecture:**
  - a separation between model output and deterministic rendering;
  - a typed design document with validated operations;
  - decision records with the alternatives considered.
- **Applied AI engineering:**
  - prompt and schema design;
  - grounding and validation of model output;
  - a multi-provider router with failover and quota management;
  - a real-model evaluation set;
  - knowing when not to call a model.
- **Computer vision in the browser:**
  - ONNX model integration through WebAssembly;
  - text detection, masking and inpainting;
  - a measured benchmark that drove the improvements.
- **Print production:** PDF/X structure, ICC colour management, CMYK conversion, page boxes, font embedding, preflight.
- **Full-stack web development:**
  - FastAPI;
  - a framework-free front end with an iframe renderer and `postMessage` protocol;
  - IndexedDB persistence;
  - direct manipulation.
- **Accessibility:** WCAG 2.2 AA contrast enforced against real backdrops, and accessibility checks in CI.
- **Testing and delivery:**
  - unit, browser end-to-end, live and evaluation testing;
  - CI-gated continuous deployment;
  - root-cause analysis of failures (for example the retired model service, and flaky CI on fast runners).
- **Security and operations:**
  - a hardened image proxy (server-side request forgery checks on every redirect, the connection pinned to the address that was checked, raster images only, a streamed size cap);
  - secrets kept out of the repository;
  - rate limiting;
  - memory-bounded processing on a 512 MB instance.
- **Licensing judgement:** a commercial-safe dependency policy, with each choice documented.

---

## 9. How it was built

**The dissertation** (2025 to 2026) was an individual, supervised project. The code in `legacy/` is exactly as submitted and is the baseline every later result is measured against.

**The continued development** is built with Claude Code, Anthropic's coding agent, used as a pair programmer. Commits it contributed to carry a `Co-Authored-By` line, so its involvement is visible in the history. Most of the refactor was done in an intensive period in December 2026.

My part in that work:
- **Direction and constraints:** zero running cost, open-weight models by default, commercial-safe licences only, output a print shop will accept, and the principle carried over from the dissertation that the model returns structure, never pixels.
- **Decisions:** choosing between the researched options at each step (for example, browser-side image processing instead of a paid GPU, and ReportLab with ICC conversion instead of headless Chrome). Each decision is recorded with its alternatives in [`docs/adr/`](docs/adr/).
- **Testing by hand:** trying designs and AI-generated reference images on the live site, alongside the automated suites, and deciding what to fix next.
- **Review and release:** reading each change, then committing and deploying it myself, gated by the automated suites in section 7.

The decision records, the progress log and the tests exist so that every part can be explained and checked, not just shown working.

---

## 10. Known limitations

**Print:**
- Text is vector. Shapes, plates and pictures are part of a 300 dpi artwork layer.
- Text with effects (shadow, glow, outline, rotation) stays in the artwork.
- The PDF/X-4 structure is tested by this project's own checks; full conformance still needs a check by a commercial prepress system.
- CMYK uses the generic FOGRA39 coated profile until the studio's own press profile is available.

**Import:**
- Fonts aren't identified; a close catalogue font is used, and any font can be requested by name.
- Glowing neon script leaves a faint haze on textured backgrounds.
- Objects are only cut out on flat backgrounds.
- The first rebuild downloads about 33 MB of models, which are then cached.

**Hosting:**
- The free tier sleeps when idle.
- The shared AI quota is rate-limited.
- Designs are stored in the browser: there are no accounts or sharing yet.

**Privacy:** uploaded images never leave the browser during import. Building a print PDF sends the rendered page to the server, where it's processed in memory and not stored.

---

## 11. Roadmap

The milestones are tracked in [`docs/ROADMAP.md`](docs/ROADMAP.md).

**Done:**
- the stabilised prototype;
- the conversation engine;
- the design catalogue and operations;
- menus;
- reference-image import (version 2);
- the vector CMYK print pipeline with preflight.

**Next:**
- a real print trial and press profile with the partner studio;
- vector shapes in the PDF;
- a brand kit (fonts, colours, logo);
- "resize to format" (poster to banner);
- click-to-isolate segmentation for photographs;
- multi-page menus;
- a usability study measured against the dissertation baseline.

---

## 12. Running locally

**Requirements:** Python 3.13, and an API key for at least one provider. Groq and Google AI Studio both have free tiers.

```powershell
python -m venv .venv
.venv\Scripts\pip install -r app/requirements.txt -r app/requirements-dev.txt
copy .env.example .env          # add GROQ_API_KEY and/or LLM_API_KEY
.venv\Scripts\python -m pytest -q
cd app
..\.venv\Scripts\python -m uvicorn main:app --env-file ..\.env --reload
```

Then open http://localhost:8000. Every setting is documented in [`.env.example`](.env.example).

**To run the browser suites:**
1. Install Playwright: `pip install playwright pypdf`, then `python -m playwright install chromium`.
2. Start the stub model and the app the same way the CI workflow does (`.github/workflows/ci.yml`).
3. Run, for example, `python tests/e2e/check_print.py http://127.0.0.1:8765 out/print`.

**Deployment:** every push to `main` runs CI. When it passes, Render rebuilds and redeploys automatically. Secrets are set in the Render dashboard and never committed.

---

## 13. Repository layout and documentation

| Path | Contents |
|---|---|
| `app/main.py` | API: AI endpoints, print endpoints, static UI, image proxy, provider router, rate limits |
| `app/assistant.py` | Conversation engine: prompts, validation, grounding, merge, reply, import rebuild |
| `app/design_ops.py` | Design document operations and catalogue validation |
| `app/print_pdf.py`, `app/preflight.py`, `app/icc/` | Print pipeline, print checks, colour profiles |
| `app/static/` | Chat UI, renderer, design catalogue, in-browser importer |
| `tests/` | Unit tests, browser suites, stub model, evaluation set, import benchmark |
| `legacy/` | The dissertation code exactly as submitted (read-only baseline) |
| `docs/` | The documents below |

| Document | Purpose |
|---|---|
| [`docs/PROJECT_CONTEXT.md`](docs/PROJECT_CONTEXT.md) | The dissertation in brief: idea, legacy architecture, results |
| [`docs/LEGACY_AUDIT.md`](docs/LEGACY_AUDIT.md) | Root cause of each dissertation failure |
| [`docs/ASSESSMENT.md`](docs/ASSESSMENT.md) | First assessment of the redeployed prototype |
| [`docs/EVOLUTION_PLAN.md`](docs/EVOLUTION_PLAN.md) | Audit, market and technical research, and the plan |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | Milestones M0 to M6 |
| [`docs/PROGRESS.md`](docs/PROGRESS.md) | Dated progress log with evidence |
| [`docs/adr/`](docs/adr/) | Architecture decision records |
| [`CHANGELOG.md`](CHANGELOG.md) | Changes by release |

---

**Author:** Harley Nemeth. With thanks to Dr Pratik Vyas for supervising the original dissertation.

**Licence:** the source is published for review. No open-source licence has been granted yet, so all rights are reserved. Third-party components keep their own licences, listed in section 6.
