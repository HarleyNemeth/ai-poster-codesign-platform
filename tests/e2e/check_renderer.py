"""Renderer checks for all templates: WCAG contrast on every text pair, fit/no clipping, empty states, export size.

Usage: python check_renderer.py <base_url> <out_dir>
Exit code 1 if any check fails. Screenshots are written to out_dir.
"""
import base64
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

TEMPLATES = ["government", "modern", "minimal", "vibrant", "corporate", "dark_mode"]
DATA = {
    "event_title": "Nottingham Coding Club",
    "event_description": "A friendly evening of beginner-friendly Python projects. Bring a laptop; snacks provided.",
    "date": "2027-03-14", "time": "18:00", "end_time": "20:30", "location": "Nottingham Central Library",
    "tagline": "Learn to code in an evening",
    "organisation_name": "NTU Computing Society", "cta_url": "example.org/register", "call_to_action": "Book your place",
}

# Independent re-computation of contrast (does not trust the renderer's own report)
AUDIT_JS = """
() => {
  const toS = c => { c/=255; return c<=0.03928 ? c/12.92 : Math.pow((c+0.055)/1.055, 2.4); };
  const parse = s => { const m=/rgba?\\(([^)]+)\\)/.exec(s||''); if(!m) return null;
    const p=m[1].split(/[\\s,\\/]+/).filter(Boolean).map(Number); return {r:p[0],g:p[1],b:p[2],a:p.length>3?p[3]:1}; };
  const L = c => 0.2126*toS(c.r)+0.7152*toS(c.g)+0.0722*toS(c.b);
  const ratio = (a,b) => (Math.max(L(a),L(b))+0.05)/(Math.min(L(a),L(b))+0.05);
  const bgOf = n => { for(; n; n=n.parentElement){ const c=parse(getComputedStyle(n).backgroundColor); if(c && c.a>=0.5) return c; } return {r:255,g:255,b:255}; };
  const out = [];
  const poster = document.getElementById('poster');
  const walker = document.createTreeWalker(poster, NodeFilter.SHOW_TEXT);
  for (let t; (t = walker.nextNode()); ) {
    const n = t.parentElement; if (!t.textContent.trim() || n.getClientRects().length === 0) continue;
    if (n.id === 'contrastMsg' || n.closest('#contrastMsg')) continue;
    const cs = getComputedStyle(n); if (cs.visibility === 'hidden') continue;
    const px = parseFloat(cs.fontSize), bold = parseInt(cs.fontWeight,10) >= 700;
    const target = (px >= 24 || (bold && px >= 18.66)) ? 3 : 4.5;
    const r = ratio(parse(cs.color), bgOf(n));
    out.push({text: t.textContent.trim().slice(0,30), ratio: Math.round(r*100)/100, target, pass: r >= target});
  }
  const pr = poster.getBoundingClientRect();
  const overflow = [...poster.querySelectorAll('*')].filter(e => e.getClientRects().length &&
      (e.scrollWidth > e.clientWidth + 1) && getComputedStyle(e).overflow === 'visible' && e.tagName !== 'IMG').map(e => e.id || e.className);
  const content = poster.querySelector('.content');
  const cr = content ? content.getBoundingClientRect() : pr;
  const spill = content ? [...content.children].filter(e => e.getClientRects().length && !e.matches('.meta-grid') && !(e.matches('.brand-bar') && poster.classList.contains('template--government'))).some(e => {
      const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
      const sc = cr.width / content.clientWidth || 1;
      const mb = Math.min(0, parseFloat(cs.marginBottom) || 0) * sc, mr = Math.min(0, parseFloat(cs.marginRight) || 0) * sc;
      return r.bottom + mb > cr.bottom + 2 || r.right + mr > cr.right + 2; }) : false;
  return { pairs: out, spill, rect: {x: pr.x, y: pr.y, w: pr.width, h: pr.height}, vw: innerWidth, vh: innerHeight,
           brandVisible: document.querySelector('.brand-bar').getClientRects().length > 0,
           alertVisible: document.getElementById('alertBanner').getClientRects().length > 0,
           overflow };
}
"""


def set_page(page, **settings):
    page.evaluate("s => window.postMessage({type:'setPage', payload:s}, location.origin)", settings)
    page.wait_for_timeout(300)


def render(page, payload):
    page.evaluate("p => window.postMessage({type:'updatePoster', payload:p}, location.origin)", payload)
    page.wait_for_timeout(250)


def main(base, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    failures = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for vp_name, vp in [("desktop", {"width": 780, "height": 1000}), ("mobile", {"width": 360, "height": 520})]:
            page = browser.new_page(viewport=vp)
            page.goto(f"{base}/poster.html")
            page.wait_for_timeout(300)
            for t in TEMPLATES:
                render(page, {**DATA, "template": t})
                a = page.evaluate(AUDIT_JS)
                bad = [x for x in a["pairs"] if not x["pass"]]
                r = a["rect"]
                clipped = r["x"] < -1 or r["y"] < -1 or r["x"] + r["w"] > a["vw"] + 1 or r["y"] + r["h"] > a["vh"] + 1
                status = "PASS" if not bad and not clipped else "FAIL"
                min_ratio = min(x["ratio"] for x in a["pairs"])
                print(f"[{vp_name:7}] {t:10} {status}  pairs={len(a['pairs'])} min_ratio={min_ratio} clipped={clipped}")
                for x in bad:
                    print("    contrast FAIL:", x)
                if bad or clipped:
                    failures.append((vp_name, t))
                page.screenshot(path=str(out / f"{vp_name}-{t}.png"))
            page.close()

        # Other formats: every template must still fit and pass contrast on small, wide and tall pages
        page = browser.new_page(viewport={"width": 780, "height": 1000})
        page.goto(f"{base}/poster.html")
        page.wait_for_timeout(300)
        for fmt in [dict(width_mm=148, height_mm=105), dict(width_mm=99, height_mm=210), dict(width_mm=850, height_mm=2000)]:
            set_page(page, **fmt, bleed_mm=3, safe_mm=5)
            for t in TEMPLATES:
                render(page, {**DATA, "template": t})
                a = page.evaluate(AUDIT_JS)
                bad = [x for x in a["pairs"] if not x["pass"]]
                label = f"{fmt['width_mm']}x{fmt['height_mm']}"
                if a["spill"]:
                    failures.append((label, t, "overflow"))
                    print(f"[format ] {label} {t} content overflows the page")
                if bad:
                    failures.append((label, t))
                    print(f"[format ] {label} {t} contrast FAIL {bad}")
            page.screenshot(path=str(out / f"format-{fmt['width_mm']}x{fmt['height_mm']}.png"))
            print(f"[format ] {fmt['width_mm']}x{fmt['height_mm']} mm: all templates checked")
        page.close()

        # Stress: very long title and description on a small page must shrink, not clip
        page = browser.new_page(viewport={"width": 780, "height": 1000})
        page.goto(f"{base}/poster.html")
        page.wait_for_timeout(300)
        set_page(page, width_mm=148, height_mm=210, bleed_mm=3, safe_mm=5)
        long = {**DATA, "event_title": "The Annual Midlands Community Gardening and Allotment Celebration Weekend",
                "event_description": " ".join(["Workshops, talks, seed swaps and family activities all weekend."] * 6)}
        for t in TEMPLATES:
            render(page, {**long, "template": t})
            a = page.evaluate(AUDIT_JS)
            if a["spill"]:
                failures.append(("long-A5", t, "overflow"))
            print(f"[stress ] A5 long content {t}: {'FAIL overflow' if a['spill'] else 'PASS'}")
        page.screenshot(path=str(out / "stress-a5.png"))
        page.close()

        # Empty states (R6): no org/logo -> no brand bar; vibrant without alert_text -> no placeholder banner
        page = browser.new_page(viewport={"width": 780, "height": 1000})
        page.goto(f"{base}/poster.html")
        page.wait_for_timeout(300)
        minimal = {k: v for k, v in DATA.items() if k not in ("organisation_name",)}
        render(page, {**minimal, "template": "vibrant", "organisation_name": ""})
        a = page.evaluate(AUDIT_JS)
        ok = not a["brandVisible"] and not a["alertVisible"]
        print(f"[empty  ] brand bar hidden={not a['brandVisible']} alert banner hidden={not a['alertVisible']} -> {'PASS' if ok else 'FAIL'}")
        if not ok:
            failures.append(("empty", "vibrant"))

        # Export: fixed page size at print-ish resolution regardless of the preview scale
        got = {}
        page.expose_function("__capture", lambda d: got.update(d=d))
        page.evaluate("""() => window.addEventListener('message', e => { if (e.data && e.data.type==='exportPNG') window.__capture(e.data.payload.dataURL); })""")
        # poster posts to window.parent, which is itself when not framed
        page.evaluate("() => window.postMessage({type:'exportRequest'}, location.origin)")
        page.wait_for_timeout(4000)
        if "d" in got:
            raw = base64.b64decode(got["d"].split(",", 1)[1])
            w, h = int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big")
            # default page: A4 trim + 3 mm bleed each side at 300 dpi
            ew, eh = round(216 / 25.4 * 300), round(303 / 25.4 * 300)
            ok = abs(w - ew) <= 3 and abs(h - eh) <= 3
            print(f"[export ] PNG {w}x{h} (expected ~{ew}x{eh}: A4 + 3 mm bleed at 300 dpi) -> {'PASS' if ok else 'FAIL'}")
            if not ok:
                failures.append(("export", f"{w}x{h}"))
            (out / "export.png").write_bytes(raw)
        else:
            print("[export ] no PNG received -> FAIL")
            failures.append(("export", "none"))
        browser.close()
    print(json.dumps({"failures": failures}))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
