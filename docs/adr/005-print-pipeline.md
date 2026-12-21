# ADR-005: Print pipeline: vector text on a CMYK art layer, PDF/X-4, preflight

- **Status:** accepted (2026-12-21)
- **Context:** the interim export was an RGB raster at 300 dpi made in the browser (html2canvas + jsPDF).
  - That isn't what a print shop wants:
    - text is pixels, so it's soft at small sizes and can't be searched or corrected in prepress;
    - colours are RGB;
    - there's no output intent;
    - html2canvas puts the second line of tightly set headings slightly too low (measured; the vector PDF matches the editor).
  - **Constraints:**
    - free hosting: Render free, 512 MB;
    - commercial-safe licences, with no Ghostscript (AGPL) and no headless Chromium on the server (RAM, and RGB only);
    - the browser stays the single renderer, so what you see is what prints.

## Decision
A **hybrid**: the browser describes the page and the server typesets it.

1. **The print snapshot (browser, `poster.js` `printSnapshot`):**
   - **Text runs:** every visible text node is split into words (DOM `Range.getClientRects`). For each word it records:
     - the box, and the baseline (canvas `fontBoundingBoxAscent`, centred in the content box);
     - the family, weight, style, size (times any ancestor scale) and colour;
     - the element id;
     - the displayed case (CSS `text-transform` is applied).
   - **Art layer:** those words are wrapped in transparent spans and the page is rasterised by html2canvas at the export DPI. The art therefore has no text in it.
   - **Text that stays in the art layer:**
     - text with effects the PDF can't reproduce exactly: shadow/glow, outline, gradient fill, filters, blend modes, transparency, rotation;
     - text in a font outside the catalogue.
     - Each case is reported, so the output always matches the screen.
   - **Placed pictures** report their natural size and drawn size, for effective-DPI checks. The background picture is included.
2. **The PDF (`app/print_pdf.py`, ReportLab BSD + pikepdf MPL-2.0):**
   - **Page:** trim + 2 × bleed + an 8 mm slug.
   - **Art layer:** placed on the bleed box.
   - **Words:** drawn as real text at the browser's positions.
     - `charSpace` is solved per word so that each word's width matches the browser's (this absorbs letter-spacing and hinting differences).
     - Text is clipped to the bleed box.
   - **Fonts:** catalogue fonts are fetched as static TTF from the Google Fonts CSS API (a non-browser user agent gets TrueType rather than WOFF2) and cached on disk. They're embedded as subsets. The OFL/Apache licences allow embedding.
     - The canvas starts on an embedded font (Bitstream Vera, shipped with ReportLab). Otherwise ReportLab references an unembedded Helvetica, which PDF/X forbids.
   - **CMYK mode (the default):**
     - the art layer and text colours are converted sRGB → **FOGRA39** (LittleCMS via Pillow ImageCms, relative colorimetric + black-point compensation);
     - near-black text becomes **K-only** (0/0/0/100), so small type has no registration blur;
     - crop marks use the registration colour (Separation `All`);
     - pikepdf adds the **PDF/X-4** identification: OutputIntent `GTS_PDFX` with the embedded profile, XMP `pdfxid:GTS_PDFXVersion`, `Trapped=False`, PDF 1.6, TrimBox/BleedBox.
   - **RGB mode:** a plain PDF with the same boxes and marks.
   - **Fallback:** if a font can't be fetched, the endpoint returns 422 and the browser falls back to the raster PDF. The same happens on any other server failure. A download always happens.
3. **Preflight (`app/preflight.py`).** It runs on the same snapshot, both inside `/print/pdf` and on its own through `/print/preflight` or by asking "is it ready to print?". It checks:
   - **Bleed:** colour reaches the edge with no bleed, or a bleed under 3 mm.
   - **Resolution:**
     - the export DPI against a size-dependent target: 300 up to A3/SRA3, 200 up to A1, 120 for banners;
     - the effective DPI of each placed picture, including the background.
   - **Text size:** error under 5.5 pt, warning under 7.5 pt on hand-held sizes.
   - **Text position:** text crossing the trim (error) or inside the safe margin (warning).
   - **Contrast** against **the real pixels behind each word.** This is possible because the art layer has the text knocked out. It takes the 20th-percentile contrast over the word's box, against the WCAG AA thresholds for normal and large text.
   - **Total ink** after CMYK conversion, against the FOGRA39 limit of 330 %.
   - It also reports what the pipeline did: text kept as artwork and why, and the CMYK conversion.
4. **Profiles:** `app/icc/` holds FOGRA39L_coated.icc (zlib/libpng; the generator waived his rights) and the Argyll sRGB.icc (MIT-style), from CTAN `colorprofiles`. See `app/icc/README.md`.

## Alternatives considered
- **WeasyPrint** renders HTML → PDF on the server. It would be a second renderer to keep pixel-identical with the editor, and it has no CMYK or PDF/X. Rejected.
- **Headless Chromium `page.pdf()`** gives vector output, but it's RGB only, uses about 300 MB of RAM (too much for Render free) and also needs a second render. Rejected.
- **Ghostscript** for the CMYK/PDF-X conversion is AGPL. Rejected per the licence policy.
- **Fully vector shapes** (backgrounds, plates and lines as PDF paths): they'd be sharper, but they need a scene-graph-to-PDF renderer for every CSS feature. The art layer at 300 dpi already meets the printer spec. Shapes can move to vector later, one element type at a time.
- **veraPDF** validates PDF/A and PDF/UA, not PDF/X. The PDF/X structure is checked by our own tests instead (`tests/test_print_pdf.py`, `tests/e2e/check_print.py`). A Ghostscript- or Acrobat-based PDF/X validation is left to the design company's RIP/preflight during the M3 print trial.

## Consequences
- \+ Type is vector and searchable, printed in K-only black where it's black. The file has PDF/X-4 structure with a FOGRA39 intent and bleed/trim boxes, and text lands where the editor shows it.
- \+ Preflight speaks a printer's language, and the contrast check uses the real background.
- − The server now does CPU work: about 0.5 s for A5 at 150 dpi locally, more for large formats. One job runs at a time (a semaphore) to stay inside 512 MB.
- − The design's rendered art layer is sent to the server for PDF building. It's processed in memory and never stored. Original uploads stay in the browser.
- − Text with effects stays raster (300 dpi), with html2canvas's small line-position drift.
- − FOGRA39 is a generic coated-paper condition. The design company's own press profile should replace it once known.
- − The PDF/X-4 claim is structural. Full conformance will be confirmed by a real prepress check at the design company (open M3 item).
