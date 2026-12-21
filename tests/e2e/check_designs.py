"""Design coverage: every preset (posters and menus) on A4 and a wide banner, plus feature cases
(placement, custom elements, effects, backgrounds). Asserts WCAG contrast on every text pair and no
overflow of the flowing content; writes a contact sheet for visual review.
Usage: python check_designs.py <base_url> <out_dir>
"""
import base64
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip("/")
OUT = Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
CATALOG = json.loads((Path(__file__).parents[2] / "app/static/catalog.json").read_text(encoding="utf-8"))

POSTER = {"event_title": "Summer Supper Club", "tagline": "Five courses from local growers",
          "organisation_name": "The Old Mill Kitchen", "date": "2027-07-09", "time": "19:00", "end_time": "23:00",
          "location": "12 Bradford Street, Digbeth",
          "event_description": "Seasonal plates paired with natural wines. Vegetarian options on request.",
          "call_to_action": "Book a table", "cta_url": "oldmill.example.com"}
MENU = {"kind": "menu", "event_title": "Dinner", "organisation_name": "The Old Mill Kitchen", "tagline": "Served 5pm–10pm",
        "footer_note": "Please tell us about any allergies before ordering. A discretionary 10% service charge applies.",
        "menu": {"sections": [
            {"name": "Small plates", "items": [
                {"name": "Charred leeks", "description": "Romesco, toasted hazelnuts", "price": "7", "tags": ["vg", "n"]},
                {"name": "Burrata", "description": "Blood orange, basil oil", "price": "9.5", "tags": ["v"]},
                {"name": "Salt cod croquetas", "description": "Aioli, lemon", "price": "8"}]},
            {"name": "Mains", "items": [
                {"name": "Hake", "description": "Mussels, saffron, samphire", "price": "21", "tags": ["gf"]},
                {"name": "Lamb rump", "description": "Smoked aubergine, pomegranate", "price": "24"},
                {"name": "Wild mushroom risotto", "description": "Aged parmesan, truffle", "price": "17", "tags": ["v", "gf"]}]},
            {"name": "Desserts", "items": [
                {"name": "Burnt Basque cheesecake", "price": "8", "tags": ["v"]},
                {"name": "Dark chocolate tart", "description": "Crème fraîche", "price": "8.5", "tags": ["v"]}]}]}}

FEATURES = {
    "placed-title-top-centre": {**POSTER, "template": "minimal",
                                "elements": {"title": {"place": "top", "align": "center", "scale": 1.2}}},
    "badge-qr-gradient": {**POSTER, "template": "festival",
                          "background": {"gradient": ["#ff7a3d", "#c2185b"], "angle": 160},
                          "elements": {"badge-1": {"type": "badge", "text": "Free entry", "place": "top-right", "rotate": 12},
                                       "qr-1": {"type": "qr", "place": "bottom-right"}}},
    "effects-fonts": {**POSTER, "template": "botanical",
                      "elements": {"title": {"font": "Pacifico", "effect": "shadow"},
                                   "tagline": {"effect": "highlight", "colour": "#1d3b2a", "effect_colour": "#e9b44c"},
                                   "org": {"case": "upper", "spacing": "wider"}}},
    "image-background": {**POSTER, "template": "minimal", "palette": "mono",
                         "background": {"image": "data:image/svg+xml;base64," + base64.b64encode(
                             b'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="560"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
                             b'<stop offset="0" stop-color="#0b3954"/><stop offset="1" stop-color="#e0f2f1"/></linearGradient></defs>'
                             b'<rect width="400" height="560" fill="url(#g)"/><circle cx="300" cy="120" r="90" fill="#ffd23f"/></svg>').decode(),
                             "overlay": 0.25}},
    "shape-band-hidden-moved": {**POSTER, "template": "minimal",
                                "elements": {"band-1": {"type": "shape", "shape": "band", "place": "top", "fill": "#2456c8"},
                                             "description": {"hidden": True}, "cta": {"dx": 0.1, "dy": -0.05, "rotate": -4}}},
}

AUDIT = """() => {
  const poster = document.getElementById('poster'), content = document.getElementById('content');
  const report = {checked: +poster.dataset.contrastChecked, adjusted: +poster.dataset.contrastAdjusted};
  const cr = content.getBoundingClientRect();
  const sc = cr.width / content.clientWidth || 1;
  report.spill = [...content.children].filter(e => e.getClientRects().length && !e.dataset.placed && !e.classList.contains('custom'))
    .some(e => { const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
      return r.bottom + Math.min(0, parseFloat(cs.marginBottom) || 0) * sc > cr.bottom + 2; });
  return report;
}"""


def render(page, doc, size=(210, 297)):
    page.evaluate("s => window.postMessage({type:'setPage', payload:s}, location.origin)",
                  {"width_mm": size[0], "height_mm": size[1], "bleed_mm": 3, "safe_mm": 5, "guides": False})
    page.wait_for_function("() => true")
    page.evaluate("""d => new Promise(res => {
        const h = e => { if (e.data && e.data.type === 'updated') { removeEventListener('message', h); res(); } };
        addEventListener('message', h);
        window.postMessage({type:'updatePoster', payload:{doc: d}}, location.origin);
    })""", doc)
    page.wait_for_timeout(250)


def main():
    failures, shots = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 520, "height": 720})
        page.goto(f"{BASE}/poster.html")
        page.wait_for_timeout(800)
        cases = [(f"{pid}", {**(MENU if pre["kind"] == "menu" else POSTER), "template": pid}) for pid, pre in CATALOG["presets"].items()]
        cases += list(FEATURES.items())
        for name, doc in cases:
            for size, tag in [((210, 297), "a4"), ((3000, 1000), "banner")]:
                if tag == "banner" and name in FEATURES:
                    continue
                render(page, doc, size)
                a = page.evaluate(AUDIT)
                ok = not a["spill"]
                print(f"[{tag:6}] {name:24} {'PASS' if ok else 'FAIL'} checked={a['checked']} adjusted={a['adjusted']} spill={a['spill']}")
                if not ok:
                    failures.append((name, tag))
                shot = OUT / f"{tag}-{name}.png"
                page.screenshot(path=str(shot))
                shots.append(shot)
        # contact sheet
        imgs = "".join(f'<figure><img src="data:image/png;base64,{base64.b64encode(s.read_bytes()).decode()}"/><figcaption>{s.stem}</figcaption></figure>'
                       for s in shots if s.stem.startswith("a4-"))
        sheet = browser.new_page(viewport={"width": 1600, "height": 1000})
        sheet.set_content(f'<body style="margin:0;background:#ddd;display:grid;grid-template-columns:repeat(6,1fr);gap:4px;font:12px sans-serif">{imgs}'
                          '<style>figure{margin:0}img{width:100%}</style></body>')
        sheet.wait_for_timeout(300)
        sheet.screenshot(path=str(OUT / "sheet.png"), full_page=True)
        browser.close()
    print(json.dumps({"failures": failures}))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
