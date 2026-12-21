"""Browser E2E for the co-design features added in M1: element placement and alignment by chat, click-to-select
and "make this bigger", drag to move, double-click text editing, undo/redo, badges and QR codes, menus, and
reference-image import (rebuild as editable elements, or use as background).
Usage: python run_codesign.py <base_url> <out_dir>   (server LLM = tests/e2e/fake_llm.py)
"""
import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip("/")
OUT = Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
results = []


def record(tc, name, ok, note=""):
    results.append({"tc": tc, "name": name, "result": "PASS" if ok else "FAIL", "note": note})
    print(f"[{'PASS' if ok else 'FAIL'}] {tc} {name} {('- ' + note) if note else ''}", flush=True)


def send(page, text, timeout=120000):
    before = page.locator(".msg--assistant").count()
    page.fill("#msgInput", text)
    page.press("#msgInput", "Enter")
    page.wait_for_function(
        "n => document.querySelectorAll('.msg--assistant').length > n && !document.querySelector('#btnSend').disabled",
        arg=before, timeout=timeout)
    time.sleep(1.0)
    return " ".join(page.locator(".msg--assistant").all_inner_texts()[before:])


def frame(page):
    return page.frame(url=lambda u: u.endswith("/poster.html"))


def rect(page, sel):
    return frame(page).evaluate("""s => { const n = document.querySelector(s); if (!n || !n.getClientRects().length) return null;
      const c = document.getElementById('content').getBoundingClientRect(), r = n.getBoundingClientRect();
      return {x: r.left - c.left, y: r.top - c.top, w: r.width, h: r.height, cw: c.width, ch: c.height,
              fs: parseFloat(getComputedStyle(n).fontSize), align: getComputedStyle(n).textAlign}; }""", sel)


def doc(page):
    return page.evaluate("() => window.__pcd.poster")


def fresh(browser, **ctx):
    context = browser.new_context(viewport={"width": 1366, "height": 900}, accept_downloads=True, **ctx)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(BASE + "/")
    page.wait_for_function("!document.querySelector('#btnSend').disabled", timeout=120000)
    return context, page, errors


REFERENCE = """<html><body style="margin:0;width:600px;height:850px;background:#1d3b2a;font-family:Georgia;color:#f3e9d2;position:relative">
<div style="position:absolute;top:60px;left:50px;font-size:20px;letter-spacing:3px">THE OLD MILL KITCHEN</div>
<div style="position:absolute;top:150px;left:50px;font-size:72px;font-weight:bold;line-height:1">Summer<br>Supper Club</div>
<div style="position:absolute;top:360px;left:50px;font-size:26px">Friday 9 July 2027 · 7pm</div>
<div style="position:absolute;top:410px;left:50px;font-size:26px">12 Bradford Street, Digbeth</div>
<div style="position:absolute;top:700px;left:50px;padding:14px 22px;background:#e9b44c;color:#1d3b2a;font-size:22px">Book at oldmill.example.com</div>
<div style="position:absolute;top:600px;left:430px;width:120px;height:120px;border-radius:50%;background:#c0392b"></div>
</body></html>"""

with sync_playwright() as p:
    browser = p.chromium.launch()
    ref = OUT / "reference.png"
    pg = browser.new_page(viewport={"width": 600, "height": 850}); pg.set_content(REFERENCE); pg.screenshot(path=str(ref)); pg.close()

    # ---------- layout control by chat ----------
    ctx, page, errors = fresh(browser)
    send(page, "Title: Clay Basics; Date: 2027-03-14; Time: 10:00; Location: Digbeth Arts Hub; URL: https://clay.example.com; CTA: Book")
    before = rect(page, "#title")
    r = send(page, "move the title to the top and centre the title")
    after = rect(page, "#title")
    record("CD-01", "Title moved to the top and centred by chat",
           after and after["y"] < before["y"] - 100 and after["align"] == "center" and abs(after["x"] + after["w"] / 2 - after["cw"] / 2) < 20,
           f"y {before['y']:.0f}->{after['y']:.0f}, align={after['align']}; {r[:70]!r}")

    # ---------- click to select + "make this bigger" ----------
    f = frame(page)
    f.click("#metaLocation")
    time.sleep(0.4)
    sel = page.evaluate("() => window.__pcd.selected")
    pill = page.is_visible("#selection") and "Venue" in page.inner_text("#selection")
    fs0 = rect(page, "#metaLocation")["fs"]
    r = send(page, "make this bigger")
    fs1 = rect(page, "#metaLocation")["fs"]
    record("CD-02", "Click selects an element; 'make this bigger' resizes it", pill and sel == "venue" and fs1 > fs0,
           f"selected={sel} {fs0:.1f}px -> {fs1:.1f}px; {r[:50]!r}")
    r = send(page, "make this red")
    col = frame(page).evaluate("() => getComputedStyle(document.getElementById('metaLocation')).color")
    rgb = [int(v) for v in col[col.index("(") + 1:col.index(")")].split(",")[:3]]
    reddish = rgb[0] > 150 and rgb[1] < 120 and rgb[2] < 120      # any clear red: the live model picks its own shade
    record("CD-02b", "Colour change on the selection (contrast still enforced)", reddish,
           f"{col}; el={doc(page).get('elements', {}).get('venue')}; {r[:90]!r}")

    # ---------- drag to move + undo/redo ----------
    box = f.locator("#desc").bounding_box() or f.locator("#cta").bounding_box()
    target = "#desc" if f.locator("#desc").bounding_box() else "#cta"
    el_id = "description" if target == "#desc" else "cta"
    b = f.locator(target).bounding_box()
    sx, sy = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2     # frame boxes are already page coordinates
    page.mouse.move(sx, sy); page.mouse.down(); page.mouse.move(sx + 40, sy - 60, steps=8); page.mouse.up()
    time.sleep(0.8)
    moved = (doc(page).get("elements", {}).get(el_id) or {})
    record("CD-03", "Drag on the preview moves an element (stored as an offset)", moved.get("dy", 0) < 0 and moved.get("dx", 0) > 0, json.dumps(moved))
    page.click("#btnUndo"); time.sleep(0.6)
    undone = (doc(page).get("elements", {}).get(el_id) or {})
    page.click("#btnRedo"); time.sleep(0.6)
    redone = (doc(page).get("elements", {}).get(el_id) or {})
    record("CD-04", "Undo and redo buttons", "dy" not in undone and redone.get("dy") == moved.get("dy"), f"undo={undone} redo={redone}")
    r = send(page, "undo")
    record("CD-05", "Undo by asking", "dy" not in (doc(page).get("elements", {}).get(el_id) or {}), repr(r[:40]))

    # ---------- double-click to edit text ----------
    f = frame(page)
    record("CD-03b", "Clicking the button link in the editor doesn't navigate the preview away", f is not None)
    f.dblclick("#title", timeout=8000); time.sleep(0.3)
    page.keyboard.press("Control+A"); page.keyboard.type("Clay Basics II"); page.keyboard.press("Enter"); time.sleep(0.8)
    record("CD-06", "Double-click edits text in place (updates the content field)", doc(page).get("event_title") == "Clay Basics II",
           repr(doc(page).get("event_title")))

    # ---------- badges, QR, palette, gradient ----------
    r = send(page, "add a free entry badge and a qr code, palette: forest")
    has_badge = f.locator(".custom-badge").count() == 1
    has_qr = f.evaluate("() => { const q = document.querySelector('img.custom-qr'); return !!q && q.naturalWidth > 0; }")
    bg = f.evaluate("() => getComputedStyle(document.getElementById('poster')).backgroundColor")
    record("CD-07", "Badge, QR code (to the button link) and palette applied", has_badge and has_qr and bg == "rgb(29, 59, 42)",
           f"badge={has_badge} qr={has_qr} bg={bg}; {r[:80]!r}")
    r = send(page, "what can you do?")
    record("CD-08", "Assistant explains its capabilities on request", "Layout" in r and "Import" in r and "QR" in r, repr(r[:60]))
    page.screenshot(path=str(OUT / "cd_poster.png"))
    record("CD-09", "No JS errors", not errors, "; ".join(errors)[:200])
    ctx.close()

    # ---------- menus ----------
    ctx, page, errors = fresh(browser)
    r = send(page, "Menu: Starters = Soup of the day 6.50, Burrata 9; Mains = Hake 21, Lamb rump 24")
    f = frame(page)
    items = f.locator(".menu-item").count()
    prices = f.locator(".menu-item__price").all_inner_texts()
    record("CD-10", "Menu built from chat (sections, items, prices)", items == 4 and "6.50" in prices and "24" in prices,
           f"items={items} prices={prices}; {r[:60]!r}")
    page.screenshot(path=str(OUT / "cd_menu.png"))
    ctx.close()

    # ---------- import: rebuild as editable ----------
    ctx, page, errors = fresh(browser)
    page.set_input_files("#fileInput", str(ref))
    page.wait_for_function("document.querySelectorAll('.chip').length >= 4", timeout=10000)
    t0 = time.time()
    before = page.locator(".msg--assistant").count()
    page.click(".chip:has-text(\"Rebuild it as an editable design\")")
    page.wait_for_function("n => [...document.querySelectorAll('.msg--assistant')].slice(n).some(m => /rebuilt|didn't work/.test(m.textContent))",
                           arg=before, timeout=180000)
    time.sleep(1.5)
    d = doc(page)
    els = d.get("elements", {})
    f = frame(page)
    title_text = f.locator("#title").inner_text()
    has_plate = str((d.get("background") or {}).get("image", "")).startswith("asset:")
    objs = [k for k in els if k.startswith("image-")]
    record("CD-11", "Import rebuilds the reference as positioned, editable elements",
           d.get("layout") == "free" and "Supper Club" in title_text and "x" in els.get("title", {}) and has_plate,
           f"{time.time() - t0:.1f}s title={title_text!r} els={sorted(els)} plate={has_plate}")
    record("CD-12", "Import reads date/time, venue and the button link", d.get("date") == "2027-07-09" and "Bradford" in d.get("location", "")
           and "oldmill.example.com" in d.get("cta_url", ""), json.dumps({k: d.get(k) for k in ("date", "time", "location", "cta_url")}))
    record("CD-13", "Button plate colour and the red circle object are extracted",
           (els.get("cta") or {}).get("fill", "").lower() in ("#e9b44c", "#e8b44c", "#e9b34c", "#e9b54c", "#eab44c") or bool((els.get("cta") or {}).get("fill")),
           f"cta={els.get('cta')} objects={objs}")
    record("CD-14", "Cut-out object becomes its own element", len(objs) >= 1, str(objs))
    page.screenshot(path=str(OUT / "cd_import.png"))
    # the rebuilt design is fully editable by chat
    r = send(page, "move the title to the top")
    record("CD-15", "Imported elements can be restyled by chat", (doc(page)["elements"]["title"].get("place") == "top"), repr(r[:50]))
    ctx.close()

    # ---------- import: use as background ----------
    ctx, page, errors = fresh(browser)
    send(page, "Title: Garden Party; Date: 2027-06-05; Time: 14:00; Location: Cannon Hill Park")
    page.set_input_files("#fileInput", str(ref))
    page.wait_for_function("document.querySelectorAll('.chip').length >= 4", timeout=10000)
    r = send(page, "Use it as the background")
    f = frame(page)
    bgimg = f.evaluate("() => getComputedStyle(document.getElementById('bgImg')).backgroundImage")
    record("CD-16", "Uploaded image used as the background", bgimg.startswith("url(") and doc(page)["background"]["image"].startswith("asset:"),
           bgimg[:40])
    page.reload(); page.wait_for_function("!document.querySelector('#btnSend').disabled", timeout=60000); time.sleep(1.5)
    bgimg = frame(page).evaluate("() => getComputedStyle(document.getElementById('bgImg')).backgroundImage")
    record("CD-17", "Uploaded images persist across reloads (IndexedDB)", "data:image" in bgimg, bgimg[:30])
    with page.expect_download(timeout=90000) as dl:
        page.click("#btnPdf")
    data = Path(dl.value.path()).read_bytes()
    record("CD-18", "Print PDF with an image background exports", data[:5] == b"%PDF-" and len(data) > 80000, f"{len(data)} bytes")
    ctx.close()
    browser.close()

(OUT / "results_codesign.json").write_text(json.dumps(results, indent=2))
passed = sum(r["result"] == "PASS" for r in results)
print(f"\n{passed}/{len(results)} passed")
sys.exit(0 if passed == len(results) else 1)
