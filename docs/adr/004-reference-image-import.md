# ADR-004: Reference image import, decomposed in the browser

- **Status:** accepted (2026-12-21)
- **Context:** clients often bring an AI-generated or photographed reference. The goal (plan, M5) is to turn it into **editable, isolated elements**, not a flat picture, at zero cost, without sending client images to a server, and without breaking the "LLM outputs structure, never pixels" rule.

## Decision
The pipeline is `app/static/importer.js`. It's lazy-loaded and runs entirely in the browser.

1. **OCR:** Tesseract.js v7 (Apache-2.0, CDN).
   - It runs on a greyscale, contrast-stretched copy.
   - **Without preprocessing,** a 72 px light-on-dark title was missed and a red circle was read as "®".
   - **With preprocessing,** all 8 lines of the test reference were read at 92–96% confidence in about 0.5 s.
   - Two passes (full size with auto layout, then half size with sparse text) are merged by box overlap.
2. **Grouping and measuring:**
   - Lines are grouped into blocks by size, gap and alignment.
   - Font size is estimated from line height (corrected for descenders).
   - Text colour and plate colour (e.g. a button) come from an Otsu ink/paper split.
3. **Background plate:**
   - Text boxes are masked and inpainted (onion-peel fill and smoothing, feathered). On flat backgrounds the fill is snapped to the page colour.
   - The result becomes `background.image`.
4. **Objects:** on flat backgrounds, connected components that differ from the page colour (and aren't text) are cut out as transparent PNGs and become `image-N` elements.
5. **Roles:** only text and geometry go to `POST /import/analyse`.
   - The LLM labels each block (title, date, venue, button, menu item…) and extracts fields, with prices and links grounded in the OCR text.
   - The server builds the design document: positioned `x`/`y`/`w`/`fs`/`colour` overrides on layout `free`, or a reflowed menu.
   - The page is set to the image's proportions.
6. **Assets stay local.** Images are stored in IndexedDB and referenced as `asset:<id>`. The server only ever sees text.
7. **Other uses of an upload,** decided by asking: use as background, add as a picture, use as logo.

## Alternatives considered
- **Qwen-Image-Layered** (Apache-2.0) gives much better layer decomposition, but it's a 20B model that needs a GPU, so it's not free to host. Kept as an optional "high fidelity" path for later.
- **PaddleOCR.js** is more accurate on stylised text but a much larger download. It's a candidate if Tesseract proves weak on real the design company references.
- **A vision LLM reading the image:** this needs image upload to a third party (privacy) and the free vision quotas are small. It may later *propose* layouts, with OCR still providing the text.
- **LaMa / SAM in ONNX** give better inpainting and click-to-isolate, at 50–200 MB model downloads. They're the next step (M5) once WebGPU coverage is confirmed.

## Consequences
- \+ Free, private and fast (about 2–4 s on a laptop). Every piece is editable by chat or direct manipulation.
- − Fonts are not identified. A close catalogue font is used and the designer can ask for any font by name.
- − The inpainting is soft on photos and gradients, and object cut-out only works on flat backgrounds.
- − Text set on photos or at strong angles may be missed. The review is the designer's: everything can be moved, edited or hidden.
