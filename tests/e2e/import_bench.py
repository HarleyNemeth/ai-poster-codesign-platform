"""Benchmark for "rebuild as editable design" (app/static/importer.js) on AI-style reference images.

Each synthetic design is rendered twice: with its text and without it (same background), which gives a ground
truth for both halves of the problem:
  * text recall: share of the expected words found in the rebuilt text blocks;
  * cleanup error: mean absolute RGB error of the cleaned background plate against the text-free render, inside the
    area the text covered (lower is better; 0 = perfect), plus "residue": how much of that area still looks like text;
  * sharpness: high-frequency energy of the plate in the text area relative to the true background (1.0 = as crisp
    as the original; well below 1 = blurry).
Usage: python import_bench.py <base_url> <out_dir> [config ...]
  configs are JSON option objects for PCDImport.analyse, e.g. '{"detector":"tesseract","inpaint":"classic"}'
"""
import base64
import io
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip("/")
OUT = Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
CONFIGS = [json.loads(c) for c in sys.argv[3:]] or [{}]

FONTS = ("https://fonts.googleapis.com/css2?family=Anton&family=Playfair+Display:wght@700&family=Pacifico"
         "&family=Poppins:wght@400;600;800&family=Bebas+Neue&display=block")
TURB = ("<svg xmlns='http://www.w3.org/2000/svg' width='100%' height='100%'><filter id='n'><feTurbulence type='fractalNoise' "
        "baseFrequency='{f}' numOctaves='5' seed='{s}'/><feColorMatrix values='{m}'/></filter><rect width='100%' height='100%' filter='url(#n)'/></svg>")


def page(w, h, bg, body):
    return f"""<html><head><link rel="stylesheet" href="{FONTS}"><style>
      body{{margin:0}} .p{{position:relative;width:{w}px;height:{h}px;overflow:hidden;{bg}}}
      .t{{position:absolute}} .notext .t{{visibility:hidden}}</style></head>
      <body><div class="p">{body}</div></body></html>"""


def texture(freq, seed, matrix, opacity=1.0, blend="normal"):
    svg = TURB.format(f=freq, s=seed, m=matrix).replace("#", "%23").replace("'", "%27")
    return (f"<div style=\"position:absolute;inset:0;opacity:{opacity};mix-blend-mode:{blend};"
            f"background:url(&quot;data:image/svg+xml;utf8,{svg}&quot;)\"></div>")


DESIGNS = [
    {"id": "jazz-neon", "w": 896, "h": 1200,
     "bg": "background:radial-gradient(circle at 30% 20%,#5b2a86,#1b1036 55%,#0a0614)",
     "deco": texture(0.012, 3, "0 0 0 0 0.35  0 0 0 0 0.2  0 0 0 0 0.6  0 0 0 0.55 0", 0.9, "screen")
             + "<div style='position:absolute;left:520px;top:640px;width:300px;height:300px;border-radius:50%;"
               "background:radial-gradient(circle,#ffb347aa,#ff6a0000 70%)'></div>",
     "text": """<div class="t" style="left:70px;top:90px;font:400 26px Poppins;letter-spacing:6px;color:#f0c8ff">THE BLUE NOTE CLUB PRESENTS</div>
       <div class="t" style="left:60px;top:170px;font:400 150px/0.95 Pacifico;color:#fff;text-shadow:0 0 18px #ff4fd8,0 0 40px #ff4fd8">Midnight<br>Jazz</div>
       <div class="t" style="left:70px;top:560px;font:600 40px Poppins;color:#ffd27a">Friday 12 March 2027 · 9pm</div>
       <div class="t" style="left:70px;top:620px;font:400 30px Poppins;color:#e9dcff">14 Gibb Street, Digbeth</div>
       <div class="t" style="left:70px;top:1040px;padding:16px 30px;border-radius:40px;background:#ff4fd8;font:600 30px Poppins;color:#1b1036">Tickets at bluenote.example.com</div>""",
     "words": ["blue", "note", "club", "presents", "midnight", "jazz", "friday", "march", "2027", "9pm", "gibb", "street",
               "digbeth", "tickets", "bluenote.example.com"]},
    {"id": "sunset-market", "w": 1024, "h": 1280,
     "bg": "background:linear-gradient(180deg,#ff9a5a 0%,#ff5e7e 45%,#6a2c70 100%)",
     "deco": "<div style='position:absolute;left:330px;top:300px;width:360px;height:360px;border-radius:50%;background:#ffe29a'></div>"
             "<svg style='position:absolute;left:0;top:560px' width='1024' height='720'><path d='M0 260 L180 120 L330 230 L520 60 L700 210 L860 110 L1024 220 L1024 720 L0 720Z' fill='#3b1d4a'/>"
             "<path d='M0 380 L240 250 L470 360 L690 240 L1024 360 L1024 720 L0 720Z' fill='#24122f'/></svg>"
             + texture(0.6, 7, "0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 0.18 0", 1, "multiply"),
     "text": """<div class="t" style="left:0;width:1024px;top:70px;text-align:center;font:400 150px/1 Anton;color:#fff;text-shadow:0 6px 0 #7a2550">DIGBETH</div>
       <div class="t" style="left:0;width:1024px;top:225px;text-align:center;font:400 64px Bebas Neue;letter-spacing:8px;color:#fff">NIGHT MARKET</div>
       <div class="t" style="left:0;width:1024px;top:900px;text-align:center;font:600 44px Poppins;color:#ffe29a">Saturday 5 June 2027</div>
       <div class="t" style="left:0;width:1024px;top:965px;text-align:center;font:400 34px Poppins;color:#fff">Street food · Live DJs · Makers</div>
       <div class="t" style="left:0;width:1024px;top:1150px;text-align:center;font:400 30px Poppins;color:#fff">Lower Trinity Street, B9</div>""",
     "words": ["digbeth", "night", "market", "saturday", "june", "2027", "street", "food", "live", "djs", "makers", "lower",
               "trinity"]},
    {"id": "paper-menu", "w": 900, "h": 1270,
     "bg": "background:#efe4cf",
     "deco": texture(0.9, 11, "0 0 0 0 0.45  0 0 0 0 0.35  0 0 0 0 0.2  0 0 0 0.22 0", 1, "multiply")
             + "<div style='position:absolute;left:80px;top:240px;width:740px;height:2px;background:#7a5a3a'></div>"
               "<div style='position:absolute;left:80px;top:690px;width:740px;height:2px;background:#7a5a3a'></div>",
     "text": """<div class="t" style="left:0;width:900px;top:80px;text-align:center;font:700 84px 'Playfair Display';color:#3d2a1a">The Old Mill</div>
       <div class="t" style="left:0;width:900px;top:190px;text-align:center;font:400 24px Poppins;letter-spacing:8px;color:#7a5a3a">DINNER MENU</div>
       <div class="t" style="left:80px;top:280px;font:700 40px 'Playfair Display';color:#3d2a1a">Starters</div>
       <div class="t" style="left:80px;top:350px;font:400 28px Poppins;color:#3d2a1a">Soup of the day</div><div class="t" style="left:720px;top:350px;font:600 28px Poppins;color:#3d2a1a">£6.50</div>
       <div class="t" style="left:80px;top:410px;font:400 28px Poppins;color:#3d2a1a">Burrata, blood orange</div><div class="t" style="left:720px;top:410px;font:600 28px Poppins;color:#3d2a1a">£9</div>
       <div class="t" style="left:80px;top:470px;font:400 28px Poppins;color:#3d2a1a">Smoked mackerel pâté</div><div class="t" style="left:720px;top:470px;font:600 28px Poppins;color:#3d2a1a">£8</div>
       <div class="t" style="left:80px;top:730px;font:700 40px 'Playfair Display';color:#3d2a1a">Mains</div>
       <div class="t" style="left:80px;top:800px;font:400 28px Poppins;color:#3d2a1a">Pan-fried hake</div><div class="t" style="left:720px;top:800px;font:600 28px Poppins;color:#3d2a1a">£21</div>
       <div class="t" style="left:80px;top:860px;font:400 28px Poppins;color:#3d2a1a">Lamb rump, salsa verde</div><div class="t" style="left:720px;top:860px;font:600 28px Poppins;color:#3d2a1a">£24</div>""",
     "words": ["old", "mill", "dinner", "menu", "starters", "soup", "day", "6.50", "burrata", "blood", "orange", "smoked",
               "mackerel", "mains", "hake", "21", "lamb", "rump", "salsa", "verde", "24"]},
    {"id": "festival-blobs", "w": 1024, "h": 1024,
     "bg": "background:radial-gradient(circle at 15% 25%,#ffd84d 0 22%,transparent 23%),radial-gradient(circle at 85% 30%,#4dd2ff 0 18%,transparent 19%),"
           "radial-gradient(circle at 70% 85%,#ff6b6b 0 25%,transparent 26%),radial-gradient(circle at 25% 80%,#7cff8a 0 15%,transparent 16%),#fff6e9",
     "deco": "",
     "text": """<div class="t" style="left:60px;top:330px;font:800 120px/0.95 Poppins;color:#111">MOSELEY<br>FOLK FEST</div>
       <div class="t" style="left:64px;top:600px;font:600 42px Poppins;color:#111">2–4 September 2027</div>
       <div class="t" style="left:64px;top:660px;font:400 32px Poppins;color:#333">Moseley Park, Birmingham</div>
       <div class="t" style="left:700px;top:120px;width:220px;height:220px;border-radius:50%;background:#111;color:#ffd84d;font:800 40px/1.05 Poppins;display:flex;align-items:center;justify-content:center;text-align:center;transform:rotate(12deg)">EARLY<br>BIRD</div>""",
     "words": ["moseley", "folk", "fest", "september", "2027", "park", "birmingham", "early", "bird"]},
]


def png_b64(path):
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()


def arr(data_url):
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(data_url.split(",", 1)[1]))).convert("RGB"), dtype=np.float32)


def hf(a):
    """high-frequency energy: mean absolute Laplacian of the luminance"""
    g = a @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    lap = np.abs(4 * g[1:-1, 1:-1] - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:])
    return lap


def score(design, res, clean, full):
    words = " ".join(b["text"] for b in res["blocks"]).lower()
    found = [w for w in design["words"] if w in words]
    plate = arr(res["plate"])
    if plate.shape != clean.shape:
        plate = np.asarray(Image.fromarray(plate.astype(np.uint8)).resize((clean.shape[1], clean.shape[0])), dtype=np.float32)
    textarea = np.abs(full - clean).sum(axis=2) > 40          # where the text actually is
    err = np.abs(plate - clean).mean(axis=2)
    residue = (np.abs(plate - full).sum(axis=2) < np.abs(plate - clean).sum(axis=2)) & textarea
    lap_p, lap_c, ta = hf(plate), hf(clean), textarea[1:-1, 1:-1]
    sharp = float(lap_p[ta].mean() / max(lap_c[ta].mean(), 1e-3))
    outside = ~np.asarray(Image.fromarray(textarea.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(31))).astype(bool)
    return {"recall": round(len(found) / len(design["words"]), 3), "missed": [w for w in design["words"] if w not in found],
            "err_text": round(float(err[textarea].mean()), 2), "err_elsewhere": round(float(err[outside].mean()), 2),
            "residue": round(float(residue.sum() / max(textarea.sum(), 1)), 3), "sharpness": round(sharp, 2),
            "blocks": len(res["blocks"]), "pictures": len(res.get("objects", [])),
            "texts": [b["text"] for b in res["blocks"]], "guesses": [o.get("guess") for o in res.get("objects", []) if o.get("lettering")]}


with sync_playwright() as p:
    browser = p.chromium.launch()
    r = browser.new_page(device_scale_factor=1)
    for d in DESIGNS:
        r.set_viewport_size({"width": d["w"], "height": d["h"]})
        r.set_content(page(d["w"], d["h"], d["bg"], d["deco"] + d["text"]))
        r.wait_for_timeout(300); r.evaluate("document.fonts.ready"); r.wait_for_timeout(400)
        r.locator(".p").screenshot(path=str(OUT / f"{d['id']}.png"))
        r.evaluate("document.body.classList.add('notext')")
        r.locator(".p").screenshot(path=str(OUT / f"{d['id']}_clean.png"))
    r.close()

    page_ = browser.new_page()
    page_.goto(BASE + "/")
    page_.wait_for_function("!document.querySelector('#btnSend').disabled", timeout=120000)
    page_.add_script_tag(url="/static/importer.js")
    page_.wait_for_function("!!window.PCDImport")
    report = []
    for cfg in CONFIGS:
        for d in DESIGNS:
            t0 = time.time()
            res = page_.evaluate("""async ([url, cfg]) => {
                const blob = await (await fetch(url)).blob();
                const f = new File([blob], 'ref.png', {type: 'image/png'});
                const r = await window.PCDImport.analyse(f, null, cfg);
                return {blocks: r.blocks, objects: r.objects.map(o => ({x: o.x, y: o.y, lettering: !!o.lettering, guess: o.guess || null})), plate: r.plate, timings: r.timings || null, debug: r.debug || null, debugLines: r.debugLines || null};
            }""", [png_b64(OUT / f"{d['id']}.png"), cfg])
            secs = time.time() - t0
            clean = np.asarray(Image.open(OUT / f"{d['id']}_clean.png").convert("RGB"), dtype=np.float32)
            full = np.asarray(Image.open(OUT / f"{d['id']}.png").convert("RGB"), dtype=np.float32)
            s = score(d, res, clean, full)
            s.update(design=d["id"], config=cfg, seconds=round(secs, 1), timings=res.get("timings"))
            tag = "-".join(f"{k}={v}" for k, v in cfg.items()) or "default"
            Image.open(io.BytesIO(base64.b64decode(res["plate"].split(",", 1)[1]))).save(OUT / f"{d['id']}__{tag}_plate.png")
            if res.get("debug"):
                Image.open(io.BytesIO(base64.b64decode(res["debug"].split(",", 1)[1]))).save(OUT / f"{d['id']}__{tag}_debug.jpg")
            for k, dl in enumerate(res.get("debugLines") or []):
                Image.open(io.BytesIO(base64.b64decode(dl["crop"].split(",", 1)[1]))).save(OUT / f"{d['id']}__line{k:02d}.png")
                print(f"   line{k:02d} conf={dl['conf']} {dl['text']!r} {dl.get('box')}", flush=True)
            report.append(s)
            print(json.dumps(s), flush=True)
    browser.close()

(OUT / "import_bench.json").write_text(json.dumps(report, indent=1))
print("\nconfig                                   design            recall  err_text  residue  sharp  secs")
for s in report:
    tag = "-".join(f"{k}={v}" for k, v in s["config"].items()) or "default"
    print(f"{tag:40s} {s['design']:16s} {s['recall']:6.2f} {s['err_text']:9.1f} {s['residue']:8.3f} {s['sharpness']:6.2f} {s['seconds']:5.1f}")
