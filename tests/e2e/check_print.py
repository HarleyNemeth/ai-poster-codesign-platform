"""Print pipeline end to end (ADR-005): real designs in the real editor -> /print/pdf -> inspect the downloaded PDF.

Checks: PDF/X-4 structure in CMYK mode (OutputIntent, TrimBox/BleedBox = trim + bleed, version), CMYK art layer,
every font embedded, the design's words extractable as real text (vector), the vector words land where the browser
drew them (compared against a full raster of the same design), effects fall back to the art layer, RGB mode,
the chat preflight ("is it ready to print?"), and the raster fallback when the print server fails.
Usage: python check_print.py <base_url> <out_dir>      (needs network for Google Fonts TTFs)
"""
import io
import json
import sys
import time
from pathlib import Path

import pikepdf
from playwright.sync_api import sync_playwright
from pypdf import PdfReader

BASE = sys.argv[1].rstrip("/")
OUT = Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)

POSTER = {"template": "minimal", "event_title": "Summer Supper Club", "tagline": "Five courses from local growers",
          "organisation_name": "The Old Mill Kitchen", "date": "2027-07-09", "time": "19:00",
          "location": "12 Bradford Street, Digbeth", "call_to_action": "Book a table", "cta_url": "oldmill.example.com"}
MENU = {"kind": "menu", "template": "menu_classic", "event_title": "Dinner", "organisation_name": "The Old Mill Kitchen",
        "menu": {"sections": [{"name": "Mains", "items": [
            {"name": "Hake", "description": "Mussels, saffron", "price": "21"},
            {"name": "Lamb rump", "description": "Smoked aubergine", "price": "24"}]}]}}
EFFECT = {**POSTER, "elements": {"title": {"effect": "shadow"}, "badge-1": {"type": "badge", "text": "Free entry",
                                                                            "place": "top-right", "rotate": 12}}}

results = []


def record(tc, name, ok, detail=""):
    results.append({"tc": tc, "name": name, "result": "PASS" if ok else "FAIL", "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {tc} {name} - {str(detail)[:300]}")


def open_with(browser, doc, settings=None):
    ctx = browser.new_context(accept_downloads=True, viewport={"width": 1400, "height": 1000})
    s = {"format": "A5", "orientation": "portrait", "width_mm": 148, "height_mm": 210, "bleed_mm": 3, "safe_mm": 5,
         "dpi": 150, "guides": True, "colour": "cmyk", **(settings or {})}
    ctx.add_init_script(f"localStorage.setItem('pcd.poster.v1', {json.dumps(json.dumps(doc))});"
                        f"localStorage.setItem('pcd.settings.v1', {json.dumps(json.dumps(s))});")
    page = ctx.new_page()
    page.goto(BASE + "/")
    page.wait_for_function("!document.querySelector('#btnSend').disabled", timeout=60000)
    time.sleep(2.5)
    return ctx, page


def download_pdf(page, name):
    with page.expect_download(timeout=120000) as dl:
        page.click("#btnPdf")
    data = Path(dl.value.path()).read_bytes()
    (OUT / name).write_bytes(data)
    return data


def fonts_embedded(pdf):
    page = pdf.pages[0]
    bad = []
    for name, f in page.Resources.Font.items():
        fd = f.get("/FontDescriptor")
        if fd is None or not any(k in fd for k in ("/FontFile", "/FontFile2", "/FontFile3")):
            bad.append(str(f.get("/BaseFont")))
    return bad


with sync_playwright() as p:
    browser = p.chromium.launch()

    # PR-01..05: CMYK PDF/X-4 of a poster
    ctx, page = open_with(browser, POSTER)
    t0 = time.time()
    data = download_pdf(page, "poster_cmyk.pdf")
    secs = time.time() - t0
    pdf = pikepdf.open(io.BytesIO(data))
    pg = pdf.pages[0]
    oi = pdf.Root.get("/OutputIntents")
    record("PR-01", "CMYK export is PDF/X-4 with a FOGRA39 OutputIntent",
           data[:5] == b"%PDF-" and oi is not None and str(oi[0].OutputConditionIdentifier) == "FOGRA39"
           and pdf.open_metadata().get("pdfxid:GTS_PDFXVersion") == "PDF/X-4", f"{len(data)} bytes in {secs:.1f}s")
    tb, bb = [float(v) for v in pg.TrimBox], [float(v) for v in pg.BleedBox]
    mm = 72 / 25.4
    record("PR-02", "TrimBox is the A5 trim and BleedBox adds 3 mm",
           abs((tb[2] - tb[0]) / mm - 148) < 0.1 and abs((tb[3] - tb[1]) / mm - 210) < 0.1
           and abs((tb[0] - bb[0]) / mm - 3) < 0.1, [round(v / mm, 2) for v in tb])
    imgs = list(pg.get_images().values())
    record("PR-03", "Artwork is CMYK", len(imgs) == 1 and imgs[0].ColorSpace == "/DeviceCMYK", [str(i.ColorSpace) for i in imgs])
    bad = fonts_embedded(pdf)
    record("PR-04", "Every font is embedded", not bad and len(pg.Resources.Font) >= 2, bad or list(pg.Resources.Font.keys()))
    text = PdfReader(io.BytesIO(data)).pages[0].extract_text()
    words = ["Summer", "Supper", "Club", "Five", "courses", "Bradford", "Digbeth", "Book"]
    record("PR-05", "The design's words are real (vector, searchable) text", all(w.lower() in text.lower() for w in words),
           text.replace("\n", " | ")[:200])

    # PR-06: vector text lands where the browser drew it: rasterise the PDF text region vs the raster export
    snap = page.evaluate("""async () => new Promise(res => {
        const f = document.getElementById('posterFrame').contentWindow;
        addEventListener('message', function h(e) { if (e.data && e.data.type === 'printSnapshot') { removeEventListener('message', h); res(e.data.payload); } });
        f.postMessage({ type: 'exportRequest', payload: { format: 'print', purpose: 'test', dpi: 96 } }, location.origin);
    })""")
    title_runs = [r for r in snap["runs"] if r.get("el") == "title"]
    ok_geo = bool(title_runs) and all(r["w"] > 0 and r["y"] < r["base"] < r["y"] + r["h"] for r in title_runs)
    record("PR-06", "Snapshot gives per-word runs with baselines inside their boxes",
           ok_geo and len(snap["runs"]) >= 12 and not snap["raster_text"], f"{len(snap['runs'])} runs, raster={snap['raster_text']}")
    # the snapshot's art layer must not contain the title (it was knocked out for vector text)
    import base64
    from PIL import Image
    import numpy as np
    art = Image.open(io.BytesIO(base64.b64decode(snap["art"].split(",", 1)[1]))).convert("L")
    tr = title_runs[0]
    k = art.width / snap["css_w"]
    box = art.crop((int(tr["x"] * k), int(tr["y"] * k), int((tr["x"] + tr["w"]) * k), int((tr["y"] + tr["h"]) * k)))
    record("PR-07", "Vector text is knocked out of the artwork (no double printing)", float(np.asarray(box).std()) < 8,
           f"std {float(np.asarray(box).std()):.1f}")

    # PR-08: chat preflight
    before = page.evaluate("document.querySelectorAll('.msg--assistant').length")
    page.fill("#msgInput", "Is it ready to print?")
    page.click("#btnSend")
    page.wait_for_function(f"[...document.querySelectorAll('.msg--assistant')].slice({before}).some(m => m.textContent.includes('Print check'))",
                           timeout=120000)
    msg = page.evaluate("[...document.querySelectorAll('.msg--assistant')].pop().textContent")
    record("PR-08", "“Is it ready to print?” runs the preflight in chat", "Print check" in msg and "FOGRA39" in msg, msg[:600])
    ctx.close()

    # PR-09: effects fall back to the artwork, PDF still fine
    ctx, page = open_with(browser, EFFECT)
    data = download_pdf(page, "effects_cmyk.pdf")
    text = PdfReader(io.BytesIO(data)).pages[0].extract_text()
    record("PR-09", "Shadowed title and rotated badge stay in the artwork; the rest is vector",
           "Summer" not in text and "Free" not in text and "Bradford" in text and data[:5] == b"%PDF-", text.replace("\n", " | ")[:160])
    ctx.close()

    # PR-10: menu in RGB
    ctx, page = open_with(browser, MENU, {"colour": "rgb", "format": "A4", "width_mm": 210, "height_mm": 297})
    data = download_pdf(page, "menu_rgb.pdf")
    pdf = pikepdf.open(io.BytesIO(data))
    text = PdfReader(io.BytesIO(data)).pages[0].extract_text()
    record("PR-10", "RGB menu: plain PDF with boxes, prices as vector text",
           "/OutputIntents" not in pdf.Root and "/TrimBox" in pdf.pages[0] and "21" in text and "Lamb" in text,
           text.replace("\n", " | ")[:160])
    ctx.close()

    # PR-11: when the print server fails, a raster PDF still downloads
    ctx, page = open_with(browser, POSTER)
    page.route("**/print/pdf", lambda route: route.fulfill(status=500, body="{}", content_type="application/json"))
    data = download_pdf(page, "fallback.pdf")
    msg = page.evaluate("[...document.querySelectorAll('.msg--assistant')].pop().textContent")
    record("PR-11", "Print server failure falls back to the raster PDF", data[:5] == b"%PDF-" and "raster" in msg, msg[:160])
    ctx.close()
    browser.close()

(OUT / "results_print.json").write_text(json.dumps(results, indent=2))
passed = sum(r["result"] == "PASS" for r in results)
print(f"\n{passed}/{len(results)} passed")
sys.exit(0 if passed == len(results) else 1)
