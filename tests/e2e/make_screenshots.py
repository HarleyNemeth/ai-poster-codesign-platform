"""Regenerates the README images in docs/images/ from a running app (the stub model is enough).

  editor.png  the editor: conversation, selection and the rendered design
  import.png  a flat reference image next to the editable design rebuilt from it
  print.png   page 1 of the exported CMYK print PDF (bleed, crop marks, slug)

Usage: python make_screenshots.py <base_url> <reference_png> [out_dir=docs/images]
Needs Playwright (Chromium) and pypdfium2 (Apache-2.0/BSD, only for rendering the PDF preview).
"""
import io
import json
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip("/")
REFERENCE = Path(sys.argv[2])
OUT = Path(sys.argv[3]) if len(sys.argv) > 3 else Path(__file__).resolve().parents[2] / "docs" / "images"
OUT.mkdir(parents=True, exist_ok=True)

POSTER = {"template": "festival", "event_title": "Digbeth Night Market", "tagline": "Street food, live DJs and makers",
          "organisation_name": "Market Collective", "date": "2027-06-05", "time": "17:00", "end_time": "23:00",
          "location": "Lower Trinity Street, Birmingham", "call_to_action": "Find out more",
          "cta_url": "nightmarket.example.com"}
SETTINGS = {"format": "A4", "orientation": "portrait", "width_mm": 210, "height_mm": 297, "bleed_mm": 3, "safe_mm": 5,
            "dpi": 300, "guides": False, "colour": "cmyk"}


def open_app(browser, doc=None, settings=None):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1, accept_downloads=True)
    script = f"localStorage.setItem('pcd.settings.v1', {json.dumps(json.dumps(settings or SETTINGS))});"
    if doc is not None:
        script += f"localStorage.setItem('pcd.poster.v1', {json.dumps(json.dumps(doc))});"
    ctx.add_init_script(script)
    page = ctx.new_page()
    page.goto(BASE + "/")
    page.wait_for_function("!document.querySelector('#btnSend').disabled", timeout=60000)
    time.sleep(2)
    return ctx, page


def send(page, text):
    n = page.evaluate("document.querySelectorAll('.msg--assistant').length")
    page.fill("#msgInput", text)
    page.click("#btnSend")
    page.wait_for_function(f"document.querySelectorAll('.msg--assistant').length > {n} && "
                           "!document.querySelector('#btnSend').disabled", timeout=180000)
    time.sleep(1.2)


def label(img, text):
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 22)
    except OSError:
        font = ImageFont.load_default()
    d.text((4, 4), text, fill=(40, 40, 40), font=font)


def side_by_side(left, right, titles, height=760):
    ims = []
    for im in (left, right):
        im = im.convert("RGB")
        im = im.resize((round(im.width * height / im.height), height))
        ims.append(im)
    pad, top = 40, 44
    sheet = Image.new("RGB", (ims[0].width + ims[1].width + pad * 3, height + top + pad), (247, 245, 240))
    x = pad
    for im, t in zip(ims, titles):
        sheet.paste(im, (x, top))
        cap = Image.new("RGB", (im.width, top - 8), (247, 245, 240))
        label(cap, t)
        sheet.paste(cap, (x, 4))
        x += im.width + pad
    return sheet


with sync_playwright() as p:
    browser = p.chromium.launch()

    # 1. editor
    ctx, page = open_app(browser, POSTER)
    send(page, "add a free entry badge")
    page.frame_locator("#posterFrame").locator("#title").click()
    time.sleep(0.5)
    send(page, "make this bigger")
    page.screenshot(path=str(OUT / "editor.png"))

    # 3. print PDF (same design)
    with page.expect_download(timeout=180000) as dl:
        page.click("#btnPdf")
    pdf_bytes = Path(dl.value.path()).read_bytes()
    ctx.close()

    # 2. import: reference -> rebuilt editable design
    ref = Image.open(REFERENCE)
    ctx, page = open_app(browser, None)
    page.set_input_files("#fileInput", str(REFERENCE))
    page.wait_for_selector('.chip:has-text("Rebuild it as an editable design")', timeout=20000)
    page.click('.chip:has-text("Rebuild it as an editable design")')
    page.wait_for_function("[...document.querySelectorAll('.msg--assistant')].some(m => /rebuilt/i.test(m.textContent))",
                           timeout=300000)
    time.sleep(2)
    rebuilt = Image.open(io.BytesIO(page.locator("#posterFrame").screenshot()))
    side_by_side(ref, rebuilt, ["Reference image (one flat picture)", "Rebuilt: every piece editable (title darkened to meet WCAG AA)"]
                 ).save(OUT / "import.png", optimize=True)
    ctx.close()
    browser.close()

import pypdfium2 as pdfium  # noqa: E402
pdf = pdfium.PdfDocument(pdf_bytes)
im = pdf[0].render(scale=1.6).to_pil().convert("RGB")
im.thumbnail((900, 1200))
im.save(OUT / "print.png", optimize=True)
for name in ("editor.png", "import.png", "print.png"):
    print(name, (OUT / name).stat().st_size // 1024, "KB")
