# ADR-004: Reference image import, decomposed in the browser

- **Status:** accepted (2026-12-21); pipeline v2 amended the same day (see below)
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
- **PaddleOCR.js** is more accurate on stylised text but a much larger download. It's a candidate if Tesseract proves weak on real references from the design company.
- **A vision LLM reading the image:** this needs image upload to a third party (privacy) and the free vision quotas are small. It may later *propose* layouts, with OCR still providing the text.
- **LaMa / SAM in ONNX** give better inpainting and click-to-isolate, at 50–200 MB model downloads. They're the next step (M5) once WebGPU coverage is confirmed.

## Consequences
- \+ Free, private and fast (about 2–4 s on a laptop). Every piece is editable by chat or direct manipulation.
- − Fonts are not identified. A close catalogue font is used and the designer can ask for any font by name.
- − The inpainting is soft on photos and gradients, and object cut-out only works on flat backgrounds.
- − Text set on photos or at strong angles may be missed. The review is the designer's: everything can be moved, edited or hidden.

## Amendment: pipeline v2 (2026-12-21)
- **Trigger:** testing with real Gemini-made designs showed two problems:
  - stylised and display text was missed (whole titles);
  - the "cleaned" backgrounds were blurred smears, with ghosts of the letters.
- **The benchmark:** `tests/e2e/import_bench.py` measures this. It renders four synthetic AI-style designs, each **with and without** their text, so the clean background is known exactly:
  - neon script on a texture;
  - a sunset with mountains;
  - a paper menu;
  - festival blobs with a rotated sticker.
- **Metrics:**
  - word recall;
  - mean colour error of the cleaned plate inside the text area (`err_text`);
  - `residue`: the share of the text area that still looks like the text version.

### Changes
1. **Text detection:** PaddleOCR **PP-OCRv5 mobile detector** (Apache-2.0, 4.8 MB ONNX), running in onnxruntime-web 1.31.1 (MIT, wasm).
   - It finds text *regions*, including script, outlined text and text on photos, with DB post-processing.
   - Small rotations are kept only when they're real (more than 6° on a sizeable line).
   - Lines are merged iteratively.
   - Tesseract then **reads** each line crop: deskewed, normalised to ink-vs-paper, PSM 7, retried with PSM 13.
   - Lines that are found but unreadable (decorative script) are kept as **lettering pictures**. They're cut out with an alpha mask and become `lettering-N` elements. The reply asks for the exact words, and retyping them puts the text in the lettering's place.
2. **Glyph masks, not boxes:**
   - ink and paper are separated per line, with the paper taken from the box's own edge;
   - the mask covers the strokes and their anti-aliasing;
   - it also covers the **glow/shadow halo**: pixels pulled from the paper colour towards the ink colour.
3. **Plates:**
   - a solid plate behind text (a button, label or sticker) is flood-filled, and accepted only if it's compact around the text;
   - it's removed with the text and rebuilt as an element: a rounded/filled text element, or a `badge` for **circles**, keeping its rotation.
4. **Cleanup by surface type, tile by tile:**
   - **Flat vector areas:** exact fills. Diffusion for one tone or a gentle gradient, nearest-colour for several flat shapes, so edges stay crisp.
   - **Textured areas:** **MI-GAN** (MIT code and weights, 28 MB ONNX pipeline), loaded only when needed.
   - **Each tile's mask includes every remaining text pixel in the crop,** so the model can't copy neighbouring letters back in.
   - **Afterwards:** pixels the model left unchanged, or filled with an out-of-range highlight, are re-filled.
5. **Grouping:** lines that look like dates and times never merge with other lines, so "when" and "where" stay separate elements.
6. **Other changes:**
   - The original image is kept (`doc.import.original`). "Show the original image as the background" / "use the cleaned one" switches between them, so the designer can compare.
   - Low-confidence reads are named in the reply for checking.
   - Models come from the Hugging Face CDN (CORS) and are cached in Cache Storage.
   - If a model can't load, the import falls back to the v1 pipeline (Tesseract layout + diffusion).

### Results
Measured with `import_bench.py`: v1 is the Tesseract layout with diffusion inpainting; v2 is the default.

| Design | v1 recall | v2 recall | v1 err_text | v2 err_text | v1 residue | v2 residue | v2 time |
|---|---|---|---|---|---|---|---|
| Neon script on texture | 0.73 | 0.93 | 81.2 | 22.7 | 0.85 | 0.32 | 17 s |
| Sunset + mountains | 0.77 | **1.00** | 76.3 | **3.3** | 0.78 | **0.00** | 6 s |
| Paper menu | 1.00 | 1.00 | 2.0 | 2.0 | 0.00 | 0.00 | 8 s |
| Festival blobs + sticker | 0.78 | **1.00** | 61.9 | **4.7** | 0.36 | **0.00** | 2 s |

- **Remaining weakness:** glowing neon script. Its glow is partly baked into the textured background, so a faint pink haze remains where the letters were. The letters themselves become a lettering picture.
- **Licences checked:**
  - PP-OCRv5 det: Apache-2.0.
  - MI-GAN: MIT.
  - onnxruntime-web: MIT.
- **Rejected:**
  - LaMa int8: Apache-2.0, 37 MB, fixed 512 px, about 5 s per tile on wasm. Slower for similar quality on these cases.
  - ppu-paddle-ocr: MIT code, but its bundled model licences are unclear.
