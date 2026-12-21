"""Print preflight (ADR-005): the checks a prepress operator runs before a file goes to press.

Runs on the same print snapshot as print_pdf.py. Because the art layer is captured with the vector text made
transparent, the pixels under each word are exactly the background that word is printed on, so contrast is
measured against what is really there (photos, gradients, plates), not against a theme colour.
Each finding: {level: error|warning|info, code, message, el?}. Errors are things a printer would reject or that
will visibly fail; warnings are risks worth a look; info is what the pipeline did on your behalf.
"""
from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np
from PIL import Image

MM_PER_PX_AT_96 = 25.4 / 96
TAC_LIMIT = 330            # FOGRA39 (ISO 12647-2 coated) total area coverage limit, %


def target_dpi(width_mm: float, height_mm: float) -> int:
    """Resolution a printer expects at the usual viewing distance for this size."""
    longest = max(width_mm, height_mm)
    if longest <= 432:     # up to A3/SRA3: hand-held
        return 300
    if longest <= 841:     # A2-A1 posters: arm's length+
        return 200
    return 120             # banners, roller banners: metres away


def _lum(rgb) -> float:
    def ch(v):
        v = v / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a, b) -> float:
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _hex(h: str):
    try:
        return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)
    except (TypeError, ValueError, IndexError):
        return 0, 0, 0


def _label(el: Optional[str]) -> str:
    if not el:
        return "Some text"
    names = {"title": "The title", "tagline": "The tagline", "org": "The organiser name", "when": "The date/time",
             "venue": "The venue", "description": "The description", "cta": "The button", "footer": "The footer",
             "alert": "The alert", "menu": "The menu", "details": "The details", "datebig": "The big date",
             "date": "The date", "time": "The time", "badge": "The badge"}
    if el in names:
        return names[el]
    return f"“{el}”"


def run(job: dict, art: Optional[Image.Image] = None, cmyk: Optional[Image.Image] = None) -> dict:
    items: List[dict] = []
    w, h = float(job["width_mm"]), float(job["height_mm"])
    b = float(job.get("bleed_mm") or 0)
    safe = float(job.get("safe_mm") or 0)
    css_w = float(job.get("css_w") or 1)
    k = (w + 2 * b) / css_w                                    # mm per snapshot px
    need = target_dpi(w, h)

    def add(level, code, message, el=None):
        items.append({"level": level, "code": code, "message": message, **({"el": el} if el else {})})

    # --- bleed ---
    if art is not None:
        a = np.asarray(art.convert("RGB"), dtype=np.int16)
        edge = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
        coloured_edge = float((np.abs(edge - 255).max(axis=1) > 12).mean())
    else:
        a, coloured_edge = None, 0.0
    if b <= 0 and coloured_edge > 0.05:
        add("error", "no-bleed", "Colour runs to the edge of the page but there's no bleed: trimming will leave white "
                                 "slivers. Set a bleed of 3 mm in Print settings.")
    elif 0 < b < 3 and coloured_edge > 0.05:
        add("warning", "small-bleed", f"The bleed is {b:g} mm; most printers ask for 3 mm.")

    # --- resolution ---
    # a quick check renders its snapshot at low resolution; judge the resolution the PDF will be exported at
    art_dpi = int(job.get("export_dpi") or job.get("art_dpi") or 0)
    if art_dpi and art_dpi < need * 0.9:
        add("warning", "art-dpi", f"Graphics are exported at {art_dpi} dpi; {need} dpi is the norm at this size "
                                  "(choose 300 dpi in Print settings). Text stays sharp either way: it's vector.")
    for im in job.get("images") or []:
        try:
            pw_mm = float(im["w"]) * k
            dpi = float(im["nat_w"]) / (pw_mm / 25.4) if pw_mm > 0 else 9999
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
        el = im.get("el")
        name = "The background picture" if el == "background" else (_label(el) if el else "A picture")
        if dpi < need * 0.5:
            add("error", "image-dpi", f"{name} is only {dpi:.0f} dpi at its printed size ({need} needed): it will look "
                                      "blurry. Use a bigger original, or print it smaller.", el)
        elif dpi < need * 0.83:
            add("warning", "image-dpi", f"{name} is {dpi:.0f} dpi at its printed size ({need} is ideal); it may look "
                                        "slightly soft up close.", el)

    # --- text: size, position, contrast ---
    runs = job.get("runs") or []
    by_el: Dict[str, dict] = {}
    for r in runs:
        try:
            x, y, rw, rh = (float(r[c]) for c in ("x", "y", "w", "h"))
            size_pt = float(r["size"]) * k * 72 / 25.4
        except (KeyError, TypeError, ValueError):
            continue
        key = r.get("el") or "_"
        g = by_el.setdefault(key, {"x0": x, "y0": y, "x1": x + rw, "y1": y + rh, "min_pt": size_pt, "worst": 99.0,
                                   "words": 0, "bold": int(r.get("weight") or 400) >= 700})
        g["x0"], g["y0"] = min(g["x0"], x), min(g["y0"], y)
        g["x1"], g["y1"] = max(g["x1"], x + rw), max(g["y1"], y + rh)
        g["min_pt"] = min(g["min_pt"], size_pt)
        g["words"] += 1
        if a is not None:
            sx, sy = a.shape[1] / css_w, a.shape[0] / float(job.get("css_h") or css_w * (h + 2 * b) / (w + 2 * b))
            x0, y0 = int(max(0, x * sx)), int(max(0, y * sy))
            x1, y1 = int(min(a.shape[1], (x + rw) * sx)), int(min(a.shape[0], (y + rh) * sy))
            if x1 - x0 >= 2 and y1 - y0 >= 2:
                patch = a[y0:y1, x0:x1].reshape(-1, 3).astype(np.float64) / 255
                lin = np.where(patch <= 0.03928, patch / 12.92, ((patch + 0.055) / 1.055) ** 2.4)
                bg_l = lin @ np.array([0.2126, 0.7152, 0.0722])
                ink_l = _lum(_hex(r.get("colour")))
                cr = (np.maximum(bg_l, ink_l) + 0.05) / (np.minimum(bg_l, ink_l) + 0.05)
                # the worst fifth of what's behind the word decides legibility (busy photos, gradients)
                g["worst"] = min(g["worst"], float(np.percentile(cr, 20)))
    trim_x0, trim_y0 = b / k, b / k
    trim_x1, trim_y1 = (b + w) / k, (b + h) / k
    safe_px = safe / k
    for el, g in by_el.items():
        el_id = None if el == "_" else el
        if g["min_pt"] < 5.5:
            add("error", "text-tiny", f"{_label(el_id)} is {g['min_pt']:.1f} pt: too small to print reliably (6 pt minimum).", el_id)
        elif g["min_pt"] < 7.5 and max(w, h) <= 432:
            add("warning", "text-small", f"{_label(el_id)} is {g['min_pt']:.1f} pt: hard to read in print (8 pt+ is safer).", el_id)
        if g["x0"] < trim_x0 or g["y0"] < trim_y0 or g["x1"] > trim_x1 or g["y1"] > trim_y1:
            add("error", "text-trim", f"{_label(el_id)} crosses the trim edge and will be cut off.", el_id)
        elif safe and (g["x0"] < trim_x0 + safe_px or g["y0"] < trim_y0 + safe_px or
                       g["x1"] > trim_x1 - safe_px or g["y1"] > trim_y1 - safe_px):
            add("warning", "text-safe", f"{_label(el_id)} is inside the {safe:g} mm safe margin: trimming can come "
                                        "close to it. Move it in a little.", el_id)
        large = g["min_pt"] >= 18 or (g["min_pt"] >= 14 and g["bold"])
        need_cr = 3.0 if large else 4.5
        if g["worst"] < need_cr:
            add("error" if g["worst"] < 2.2 else "warning", "contrast",
                f"{_label(el_id)} has a contrast of {g['worst']:.1f}:1 against what's behind it ({need_cr:g}:1 needed "
                "for WCAG AA): it may be hard to read in print.", el_id)

    # --- ink coverage (after the CMYK conversion) ---
    if cmyk is not None:
        cm = np.asarray(cmyk, dtype=np.uint16)
        tac = cm.sum(axis=2) * (100 / 255)
        over = float((tac > TAC_LIMIT).mean())
        if over > 0.002:
            add("warning", "tac", f"{over * 100:.1f}% of the page goes over {TAC_LIMIT}% total ink "
                                  f"(max {tac.max():.0f}%): it can set off or dry slowly. Lighten the darkest areas.")

    # --- what the pipeline did ---
    rasterised = sorted({(t.get("el") or "", t.get("reason") or "") for t in job.get("raster_text") or []})
    if rasterised:
        names = ", ".join(sorted({_label(e or None) for e, _ in rasterised}))
        reasons = ", ".join(sorted({r for _, r in rasterised if r}))
        add("info", "raster-text", f"{names} printed as part of the artwork at {art_dpi or 300} dpi "
                                   f"(because of: {reasons}); everything else is vector text.")
    if str(job.get("colour") or "cmyk") == "cmyk":
        add("info", "cmyk", "Colours converted to CMYK (FOGRA39, coated paper); black text printed as 100% K only. "
                            "Screen colours, especially bright blues, greens and pinks, will look a little duller in print.")

    errors = sum(1 for i in items if i["level"] == "error")
    warnings = sum(1 for i in items if i["level"] == "warning")
    status = "fix" if errors else ("check" if warnings else "ready")
    summary = {"ready": "Ready to print: no problems found.",
               "check": f"Printable, with {warnings} thing{'s' if warnings != 1 else ''} worth checking.",
               "fix": f"{errors} problem{'s' if errors != 1 else ''} to fix before printing"
                      + (f" (and {warnings} to check)" if warnings else "") + "."}[status]
    return {"status": status, "summary": summary, "errors": errors, "warnings": warnings, "items": items,
            "target_dpi": need}
