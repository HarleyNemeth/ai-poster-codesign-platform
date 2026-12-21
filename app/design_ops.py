"""Design operations: the typed, validated edits the assistant can make to a design document.

The model proposes operations in JSON; everything here is deterministic. Each validator returns the
operations it accepts plus human-readable notes (for the reply) and problems (things it refused and why).
The catalogue of presets, layouts, palettes and fonts is shared with the renderer (static/catalog.json).

Document shape (all keys optional):
  content fields ........ event_title, tagline, date, ... (see assistant.CONTENT_FIELDS)
  kind .................. "poster" | "menu"
  template .............. preset id (sets layout + palette + fonts in one go)
  layout/palette/fonts .. individual overrides of the preset
  font/body_font ........ named heading/body family, or "serif" | "sans" | "display"
  colour_scheme ......... {background, foreground, accent, panel} hex overrides
  title_scale, align .... global title size and alignment
  background ............ {gradient:[a,b], angle, image, fit, opacity, overlay, overlay_colour, blur}
  elements .............. {role-or-id: overrides}; custom elements also carry "type"
  menu .................. {sections:[{name, note, items:[{name, description, price, tags}]}]}
"""
from __future__ import annotations

import copy
import json
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional, Tuple

CATALOG = json.loads((Path(__file__).parent / "static" / "catalog.json").read_text(encoding="utf-8"))
PRESETS: Dict[str, dict] = CATALOG["presets"]
LAYOUTS: Dict[str, dict] = CATALOG["layouts"]
PALETTES: Dict[str, dict] = CATALOG["palettes"]
PAIRINGS: Dict[str, dict] = CATALOG["pairings"]
FONTS: Dict[str, dict] = CATALOG["fonts"]
DIET = CATALOG["dietary_tags"]

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# Elements every design has (role elements), with friendly names for replies
ROLES = {
    "title": "title", "tagline": "tagline", "org": "organiser name", "logo": "logo", "alert": "banner",
    "image": "picture", "details": "event details", "date": "date", "time": "time", "venue": "venue",
    "when": "date and time", "description": "description", "cta": "button", "menu": "menu",
    "footer": "footer note", "datebig": "big date",
}
ROLE_SYNONYMS = {
    "heading": "title", "headline": "title", "name": "title", "subtitle": "tagline", "subheading": "tagline",
    "organiser": "org", "organizer": "org", "organisation": "org", "organization": "org", "brand": "org", "host": "org",
    "button": "cta", "call_to_action": "cta", "link": "cta", "location": "venue", "address": "venue",
    "info": "details", "meta": "details", "event_details": "details", "body": "description", "text": "description",
    "picture": "image", "photo": "image", "hero": "image", "banner": "alert", "footnote": "footer", "allergens": "footer",
    "prices": "menu", "items": "menu", "big_date": "datebig",
}
PLACES = {"top-left", "top", "top-right", "left", "center", "right", "bottom-left", "bottom", "bottom-right"}
PLACE_SYNONYMS = {"centre": "center", "middle": "center", "top-center": "top", "top-centre": "top", "bottom-center": "bottom",
                  "bottom-centre": "bottom", "center-left": "left", "middle-left": "left", "center-right": "right",
                  "middle-right": "right", "upper-left": "top-left", "upper-right": "top-right", "lower-left": "bottom-left",
                  "lower-right": "bottom-right", "top-middle": "top", "bottom-middle": "bottom"}
PLACE_WORDS = {"top-left": "top left", "top": "top", "top-right": "top right", "left": "left", "center": "centre",
               "right": "right", "bottom-left": "bottom left", "bottom": "bottom", "bottom-right": "bottom right"}
MOVE_AMOUNT = {"small": 0.02, "medium": 0.05, "large": 0.12}
SIZE_STEP = {"larger": 1.2, "bigger": 1.2, "smaller": 1 / 1.2, "much larger": 1.5, "much bigger": 1.5, "much smaller": 1 / 1.5}
SCALE_MIN, SCALE_MAX = 0.3, 3.0
WEIGHTS = {"light", "regular", "medium", "bold", "black"}
CASES = {"upper", "normal", "title"}
SPACINGS = {"tight", "normal", "wide", "wider"}
EFFECTS = {"shadow", "outline", "highlight", "none"}
CUSTOM_TYPES = {"text", "badge", "shape", "line", "qr", "image"}
SHAPES = {"rectangle", "circle", "band"}
FONT_CATEGORY_DEFAULT = {"serif": "Cormorant Garamond", "sans": "Inter", "display": "Anton", "script": "Pacifico",
                         "handwritten": "Caveat", "slab": "Roboto Slab", "condensed": "Bebas Neue"}
MAX_CUSTOM = 30


# ---------- helpers ----------

def _hex(v) -> Optional[str]:
    v = str(v or "").strip()
    return v.lower() if HEX_RE.match(v) else None


def _num(v, lo: float, hi: float) -> Optional[float]:
    try:
        x = float(str(v).strip().rstrip("%°"))
    except (TypeError, ValueError):
        return None
    return max(lo, min(hi, x))


def _key(s) -> str:
    return re.sub(r"[\s\-]+", "_", str(s or "").strip().lower())


def match_id(value, table: Dict[str, dict]) -> Optional[str]:
    """Match an id or a display label ("Gallery", "Two-column menu") to a catalogue key."""
    k = _key(value)
    if not k:
        return None
    for tid, entry in table.items():
        if k in (_key(tid), _key(entry.get("label", ""))):
            return tid
    return None


def match_font(value) -> Optional[str]:
    v = str(value or "").strip().lower()
    if not v or v == "default":
        return None
    for fam in FONTS:
        if fam.lower() == v:
            return fam
    if v in FONT_CATEGORY_DEFAULT:
        return FONT_CATEGORY_DEFAULT[v]
    return None


def is_menu(doc: dict) -> bool:
    if doc.get("kind") == "menu":
        return True
    t = doc.get("template")
    return bool(t in PRESETS and PRESETS[t]["kind"] == "menu")


def preset_label(tid: str) -> str:
    return PRESETS.get(tid, {}).get("label", tid)


def element_label(eid: str, doc: dict) -> str:
    if eid in ROLES:
        return ROLES[eid]
    e = (doc.get("elements") or {}).get(eid) or {}
    t = e.get("type", "element")
    if t in ("text", "badge") and e.get("text"):
        return f"“{e['text'][:24]}” {'badge' if t == 'badge' else 'text'}"
    return {"qr": "QR code", "shape": "shape", "line": "line", "image": "image"}.get(t, "element")


# ---------- style: preset / layout / palette / fonts / kind ----------

def validate_design(raw: dict, doc: dict) -> Tuple[dict, List[str]]:
    out: dict = {}
    problems: List[str] = []
    if not isinstance(raw, dict):
        return out, problems
    kind = str(raw.get("kind") or "").lower()
    if kind in ("poster", "menu", "flyer", "banner"):
        out["kind"] = "menu" if kind == "menu" else "poster"
    for key, table in (("layout", LAYOUTS), ("palette", PALETTES), ("fonts", PAIRINGS)):
        if raw.get(key):
            tid = match_id(raw[key], table)
            if tid:
                out[key] = tid
            else:
                problems.append(f"there's no {key} called “{raw[key]}”")
    for key in ("font", "body_font"):
        if raw.get(key):
            v = str(raw[key]).strip().lower()
            if key == "font" and v in ("serif", "sans", "display", "default"):
                out[key] = v
            else:
                fam = match_font(raw[key])
                if fam:
                    out[key] = fam
                elif v != "default":
                    problems.append(f"the font “{raw[key]}” isn't available (I use free, print-safe Google Fonts)")
    if raw.get("panel"):
        h = _hex(raw["panel"])
        if h:
            out.setdefault("colours", {})["panel"] = h
    ds = str(raw.get("details_style") or "").lower()
    if ds in ("grid", "lines"):
        out["details_style"] = ds
    return out, problems


def apply_design(doc: dict, design: dict) -> List[str]:
    notes: List[str] = []
    if "kind" in design and design["kind"] != ("menu" if is_menu(doc) else "poster"):
        doc["kind"] = design["kind"]
        if design["kind"] == "menu" and not is_menu_preset(doc.get("template")):
            doc["template"] = "menu_classic"
            for k in ("layout",):
                doc.pop(k, None)
            notes.append("turned this into a menu (Classic menu design)")
        elif design["kind"] == "poster" and is_menu_preset(doc.get("template")):
            doc["template"] = "minimal"
            doc.pop("layout", None)
            notes.append("turned this back into a poster")
    for key, word, table in (("layout", "layout", LAYOUTS), ("palette", "colour palette", PALETTES), ("fonts", "font pairing", PAIRINGS)):
        if key in design and doc.get(key) != design[key]:
            doc[key] = design[key]
            notes.append(f"switched to the {table[design[key]]['label']} {word}")
            if key == "palette" and isinstance(doc.get("colour_scheme"), dict):
                doc.pop("colour_scheme", None)   # a new palette replaces earlier custom colours
            if key == "fonts":
                doc.pop("font", None)
    if "font" in design and design["font"] not in ("serif", "sans", "display", "default") and doc.get("font") != design["font"]:
        doc["font"] = design["font"]
        notes.append(f"set the heading font to {design['font']}")
    if "body_font" in design and doc.get("body_font") != design["body_font"]:
        doc["body_font"] = design["body_font"]
        notes.append(f"set the body font to {design['body_font']}")
    if "details_style" in design and doc.get("details_style") != design["details_style"]:
        doc["details_style"] = design["details_style"]
        notes.append("showed the details as plain lines" if design["details_style"] == "lines" else "showed the details with labels")
    return notes


def is_menu_preset(tid) -> bool:
    return bool(tid in PRESETS and PRESETS[tid]["kind"] == "menu")


# ---------- background ----------

def validate_background(raw, user_text: str) -> Tuple[dict, List[str]]:
    out: dict = {}
    problems: List[str] = []
    if not isinstance(raw, dict):
        return out, problems
    if raw.get("colour") or raw.get("color"):
        h = _hex(raw.get("colour") or raw.get("color"))
        if h:
            out["colour"] = h
    g = raw.get("gradient")
    if isinstance(g, list) and len(g) >= 2 and _hex(g[0]) and _hex(g[1]):
        out["gradient"] = [_hex(g[0]), _hex(g[1])]
        a = _num(raw.get("angle", 180), 0, 360)
        out["angle"] = int(a if a is not None else 180)
    elif g in (None, False, "none") and "gradient" in raw:
        out["gradient"] = None
    img = raw.get("image")
    if img in ("remove", "none", None) and "image" in raw:
        out["image"] = None
    elif isinstance(img, str) and img.strip().lower() in ("original", "cleaned"):
        out["image"] = img.strip().lower()          # resolved against the imported reference in apply_background
    elif isinstance(img, str) and img:
        url = img.strip()
        host = re.sub(r"^https?://(www\.)?", "", url.lower()).rstrip("/")
        if re.match(r"^https?://", url) and host and host in (user_text or "").lower():
            out["image"] = url
        else:
            problems.append("I can only use a background picture you upload or link to")
    for k, lo, hi, scale in (("overlay", 0, 85, 100), ("blur", 0, 30, 1), ("opacity", 5, 100, 100)):
        if raw.get(k) is not None:
            v = _num(raw[k], lo, hi)
            if v is not None:
                out[k] = round(v / scale, 3) if scale != 1 else int(v)
    if _hex(raw.get("overlay_colour")):
        out["overlay_colour"] = _hex(raw["overlay_colour"])
    if str(raw.get("fit") or "").lower() in ("cover", "contain"):
        out["fit"] = raw["fit"].lower()
    if raw.get("reset") is True or raw.get("clear") is True:
        out = {k: None for k in ("gradient", "angle", "image", "overlay", "overlay_colour", "blur", "opacity", "fit")}
    return out, problems


def apply_background(doc: dict, bg: dict) -> List[str]:
    notes: List[str] = []
    if not bg:
        return notes
    cur = dict(doc.get("background") or {})
    if bg.get("image") in ("original", "cleaned"):
        ref = (doc.get("import") or {}).get(bg["image"]) if isinstance(doc.get("import"), dict) else None
        if not ref:
            bg = {k: v for k, v in bg.items() if k != "image"}
            notes.append("there's no imported image to switch to (upload one with the paperclip)")
        else:
            notes.append("put the original image back as the background" if bg["image"] == "original"
                         else "switched to the cleaned background (text removed)")
            bg = {**bg, "image": ref}
            cur["image"] = ref
    if "colour" in bg:
        scheme = dict(doc.get("colour_scheme") or {}) if isinstance(doc.get("colour_scheme"), dict) else {}
        scheme["background"] = bg["colour"]
        doc["colour_scheme"] = scheme
        notes.append(f"set the background colour to {bg['colour']}")
    for k, v in bg.items():
        if k == "colour":
            continue
        if v is None:
            if cur.pop(k, None) is not None:
                notes.append({"gradient": "removed the gradient", "image": "removed the background picture"}.get(k, f"removed the {k}"))
        elif cur.get(k) != v:
            cur[k] = v
            notes.append({"gradient": "added a gradient background", "image": "set the background picture",
                          "overlay": f"set the darkening overlay to {round(v * 100)}%" if k == "overlay" else "",
                          "blur": f"blurred the background picture ({v}px)" if v else "removed the blur",
                          "opacity": f"set the background picture opacity to {round(v * 100)}%" if k == "opacity" else "",
                          "fit": f"set the picture to {v}", "overlay_colour": "changed the overlay colour",
                          "angle": ""}.get(k, ""))
    if cur:
        doc["background"] = cur
    else:
        doc.pop("background", None)
    return [n for n in notes if n]


# ---------- per-element changes ----------

def resolve_target(raw, doc: dict, selected: Optional[str]) -> Optional[str]:
    els = doc.get("elements") or {}
    if isinstance(raw, str) and raw.strip() in els:          # exact element id ("lettering-1", "text-3")
        return raw.strip()
    t = _key(raw)
    if t in ("selected", "this", "it", "selection") and selected:
        t = selected
    t = ROLE_SYNONYMS.get(t, t)
    els = doc.get("elements") or {}
    if t in ROLES or t in els:
        lines_mode = is_menu(doc) or doc.get("layout") == "free" or doc.get("details_style") == "lines"
        if lines_mode and t in ("date", "time"):
            return "when"
        return t
    # loose match against custom element ids/texts ("the badge" -> badge-1)
    for eid, e in els.items():
        if e and e.get("type") and (t == e["type"] or t.startswith(e["type"])):
            return eid
    return None


def validate_element_ops(raw, doc: dict, selected: Optional[str]) -> Tuple[List[Tuple[str, dict]], List[str]]:
    ops: List[Tuple[str, dict]] = []
    problems: List[str] = []
    if not isinstance(raw, list):
        return ops, problems
    for item in raw[:20]:
        if not isinstance(item, dict):
            continue
        target = resolve_target(item.get("target"), doc, selected)
        if not target:
            if _key(item.get("target")) in ("selected", "this", "it"):
                problems.append("nothing is selected: click an element on the poster first, or name it")
            elif item.get("target"):
                problems.append(f"there's no “{item.get('target')}” on the design")
            continue
        current = ((doc.get("elements") or {}).get(target) or {})
        ch: dict = {}
        if item.get("reset") is True:
            ch["reset"] = True
        place = _key(item.get("place")).replace("_", "-")
        place = PLACE_SYNONYMS.get(place, place)
        if place in PLACES:
            ch["place"] = place
        elif place == "reset":
            ch["place"] = None
        move = str(item.get("move") or "").lower()
        if move in ("up", "down", "left", "right"):
            amt = MOVE_AMOUNT.get(str(item.get("amount") or "medium").lower(), 0.05)
            dx = (current.get("dx") or 0) + (amt if move == "right" else -amt if move == "left" else 0)
            dy = (current.get("dy") or 0) + (amt if move == "down" else -amt if move == "up" else 0)
            ch["dx"], ch["dy"] = round(max(-1, min(1, dx)), 4), round(max(-1, min(1, dy)), 4)
            ch["_move"] = move
        align = str(item.get("align") or "").lower().replace("centre", "center")
        if align in ("left", "center", "right"):
            ch["align"] = align
        size = str(item.get("size") or "").lower()
        scale = float(current.get("scale") or 1.0)
        if size in SIZE_STEP:
            ch["scale"] = round(max(SCALE_MIN, min(SCALE_MAX, scale * SIZE_STEP[size])), 3)
        elif size in ("reset", "default"):
            ch["scale"] = None
        elif _num(size, 30, 300) is not None and re.match(r"^\d+(\.\d+)?%?$", size):
            ch["scale"] = round(_num(size, 30, 300) / 100, 3)
        for key in ("colour", "color"):
            if item.get(key):
                h = _hex(item[key])
                if h:
                    ch["colour"] = h
        if _hex(item.get("fill")):
            ch["fill"] = _hex(item["fill"])
        if item.get("font"):
            fam = match_font(item["font"])
            if fam:
                ch["font"] = fam
            elif str(item["font"]).lower() == "default":
                ch["font"] = None
            else:
                problems.append(f"the font “{item['font']}” isn't available")
        for key, allowed in (("weight", WEIGHTS), ("case", CASES), ("spacing", SPACINGS), ("effect", EFFECTS)):
            v = str(item.get(key) or "").lower()
            if v == "uppercase":
                v = "upper"
            if v in allowed:
                ch[key] = None if (key == "effect" and v == "none") else v
        if _hex(item.get("effect_colour")):
            ch["effect_colour"] = _hex(item["effect_colour"])
        if item.get("rotate") is not None:
            r = _num(item["rotate"], -180, 180)
            if r is not None:
                ch["rotate"] = None if r == 0 else int(r)
        if item.get("opacity") is not None:
            o = _num(item["opacity"], 5, 100)
            if o is not None:
                ch["opacity"] = None if o >= 100 else round(o / 100, 2)
        if isinstance(item.get("hidden"), bool):
            ch["hidden"] = item["hidden"] or None
        layer = str(item.get("layer") or "").lower()
        if layer in ("front", "back"):
            ch["layer"] = layer
        if isinstance(item.get("locked"), bool):
            ch["locked"] = item["locked"] or None
        if item.get("width") is not None:
            w = _num(item["width"], 5, 100)
            if w is not None:
                ch["w"] = round(w / 100, 3)
        if item.get("text") is not None and current.get("type") in ("text", "badge"):
            txt = re.sub(r"\s+", " ", str(item["text"])).strip()[:200]
            if txt:
                ch["text"] = txt
        if current.get("locked") and ch and ch.get("locked") is not None and not set(ch) - {"locked"} - {"_move"}:
            pass
        elif current.get("locked") and ch and "locked" not in ch:
            problems.append(f"the {element_label(target, doc)} is locked: say “unlock the {element_label(target, doc)}” first")
            continue
        if ch:
            ops.append((target, ch))
    return ops, problems


def describe_change(target: str, ch: dict, doc: dict) -> str:
    label = element_label(target, doc)
    bits: List[str] = []
    if ch.get("reset"):
        return f"reset the {label} to the design's default"
    if "place" in ch:
        bits.append(f"moved the {label} to the {PLACE_WORDS[ch['place']]}" if ch["place"] else f"put the {label} back in the layout")
    if "_move" in ch:
        bits.append(f"nudged the {label} {ch['_move']}")
    if "align" in ch:
        bits.append({"center": f"centred the {label}", "left": f"left-aligned the {label}", "right": f"right-aligned the {label}"}[ch["align"]])
    if "scale" in ch:
        cur = float(((doc.get("elements") or {}).get(target) or {}).get("scale") or 1.0)
        if ch["scale"] is None:
            bits.append(f"reset the {label} size")
        else:
            bits.append(f"made the {label} {'larger' if ch['scale'] > cur else 'smaller'} ({round(ch['scale'] * 100)}%)")
    if "colour" in ch:
        bits.append(f"coloured the {label} {ch['colour']}")
    if "fill" in ch:
        bits.append(f"filled the {label} with {ch['fill']}")
    if "font" in ch:
        bits.append(f"set the {label} in {ch['font']}" if ch["font"] else f"restored the {label} font")
    if "weight" in ch:
        bits.append(f"made the {label} {ch['weight']}")
    if "case" in ch:
        bits.append({"upper": f"set the {label} in capitals", "normal": f"set the {label} in normal case",
                     "title": f"set the {label} in title case"}[ch["case"]])
    if "spacing" in ch:
        bits.append(f"set {ch['spacing']} letter spacing on the {label}")
    if "effect" in ch:
        bits.append(f"added a {ch['effect']} to the {label}" if ch["effect"] else f"removed the effect from the {label}")
    if "rotate" in ch:
        bits.append(f"rotated the {label} {ch['rotate']}°" if ch["rotate"] else f"straightened the {label}")
    if "opacity" in ch:
        bits.append(f"set the {label} to {round(ch['opacity'] * 100)}% opacity" if ch["opacity"] else f"made the {label} fully opaque")
    if "hidden" in ch:
        bits.append(f"hid the {label}" if ch["hidden"] else f"showed the {label}")
    if "layer" in ch:
        bits.append(f"brought the {label} to the front" if ch["layer"] == "front" else f"sent the {label} to the back")
    if "locked" in ch:
        bits.append(f"locked the {label}" if ch["locked"] else f"unlocked the {label}")
    if "w" in ch:
        bits.append(f"set the {label} width to {round(ch['w'] * 100)}% of the page")
    if "text" in ch:
        bits.append(f"changed the {label} text")
    return "; ".join(bits)


def apply_element_ops(doc: dict, ops: List[Tuple[str, dict]]) -> List[str]:
    notes: List[str] = []
    els = copy.deepcopy(doc.get("elements") or {})
    for target, ch in ops:
        note = describe_change(target, ch, {**doc, "elements": els})
        cur = dict(els.get(target) or {})
        if ch.get("reset"):
            keep = {k: cur[k] for k in ("type", "text", "shape", "src") if k in cur}
            cur = keep
        else:
            if "place" in ch:   # placing by name starts from a clean position
                for k in ("dx", "dy", "x", "y"):
                    cur.pop(k, None)
            for k, v in ch.items():
                if k.startswith("_"):
                    continue
                if v is None:
                    cur.pop(k, None)
                else:
                    cur[k] = v
        if cur:
            els[target] = cur
        else:
            els.pop(target, None)
        if note:
            notes.append(note)
    if els:
        doc["elements"] = els
    else:
        doc.pop("elements", None)
    return notes


# ---------- adding / removing custom elements ----------

def validate_additions(raw, doc: dict, user_text: str) -> Tuple[List[dict], List[str]]:
    out: List[dict] = []
    problems: List[str] = []
    if not isinstance(raw, list):
        return out, problems
    count = sum(1 for e in (doc.get("elements") or {}).values() if e and e.get("type"))
    for item in raw[:8]:
        if not isinstance(item, dict):
            continue
        t = str(item.get("type") or "").lower()
        if t == "qr_code":
            t = "qr"
        if t not in CUSTOM_TYPES:
            continue
        if count + len(out) >= MAX_CUSTOM:
            problems.append("that's the maximum number of added elements")
            break
        e: dict = {"type": t}
        text = re.sub(r"\s+", " ", str(item.get("text") or "")).strip()
        if t in ("text", "badge"):
            if not text:
                problems.append(f"a {t} needs some text")
                continue
            e["text"] = text[:30] if t == "badge" else text[:200]
        if t == "qr":
            link = text or doc.get("cta_url") or ""
            if text:
                host = re.sub(r"^https?://(www\.)?", "", text.lower()).rstrip("/")
                if not host or host not in (user_text or "").lower():
                    problems.append("a QR code has to point at a link you gave me")
                    continue
            if not link:
                problems.append("tell me the link the QR code should open")
                continue
            e["text"] = link
        if t == "image":
            src = text or str(item.get("src") or "")
            host = re.sub(r"^https?://(www\.)?", "", src.lower()).rstrip("/")
            if not re.match(r"^https?://", src) or host not in (user_text or "").lower():
                problems.append("upload the picture with the paperclip button, or give me its link")
                continue
            e["src"] = src
        if t == "shape":
            shape = str(item.get("shape") or "rectangle").lower()
            e["shape"] = shape if shape in SHAPES else "rectangle"
        place = PLACE_SYNONYMS.get(_key(item.get("place")).replace("_", "-"), _key(item.get("place")).replace("_", "-"))
        e["place"] = place if place in PLACES else {"badge": "top-right", "qr": "bottom-right", "shape": "top", "line": "center"}.get(t, "center")
        size = str(item.get("size") or "").lower()
        if size in ("small", "medium", "large"):
            e["scale"] = {"small": 0.75, "medium": 1.0, "large": 1.5}[size]
        for key in ("colour", "color"):
            if _hex(item.get(key)):
                e["colour"] = _hex(item[key])
        if _hex(item.get("fill")):
            e["fill"] = _hex(item["fill"])
        if item.get("rotate") is not None and _num(item["rotate"], -180, 180):
            e["rotate"] = int(_num(item["rotate"], -180, 180))
        for key, lo, hi in (("width", 5, 100), ("height", 1, 100)):
            if item.get(key) is not None and _num(item[key], lo, hi) is not None:
                e["w" if key == "width" else "h"] = round(_num(item[key], lo, hi) / 100, 3)
        if t in ("text", "badge") and item.get("font") and match_font(item["font"]):
            e["font"] = match_font(item["font"])
        out.append(e)
    return out, problems


def apply_additions(doc: dict, adds: List[dict]) -> List[str]:
    notes: List[str] = []
    els = dict(doc.get("elements") or {})
    for e in adds:
        n = 1
        while f"{e['type']}-{n}" in els:
            n += 1
        eid = f"{e['type']}-{n}"
        els[eid] = e
        label = {"text": f"the text “{e.get('text', '')[:30]}”", "badge": f"a “{e.get('text', '')}” badge",
                 "shape": f"a {e.get('shape', 'shape')}", "line": "a line", "qr": "a QR code for " + re.sub(r"^https?://", "", e.get("text", "")),
                 "image": "the picture"}[e["type"]]
        notes.append(f"added {label} ({PLACE_WORDS.get(e.get('place', 'center'), 'centre')})")
    if els:
        doc["elements"] = els
    return notes


def apply_removals(doc: dict, raw, selected: Optional[str]) -> Tuple[List[str], List[str]]:
    notes, problems = [], []
    if not isinstance(raw, list):
        return notes, problems
    els = dict(doc.get("elements") or {})
    for r in raw[:10]:
        eid = resolve_target(r, doc, selected)
        if eid and eid in els and els[eid].get("type"):
            notes.append(f"removed the {element_label(eid, doc)}")
            els.pop(eid)
        elif eid in ROLES:
            cur = dict(els.get(eid) or {})
            cur["hidden"] = True
            els[eid] = cur
            notes.append(f"hid the {ROLES[eid]}")
        else:
            problems.append(f"couldn't find “{r}” to remove")
    if els:
        doc["elements"] = els
    else:
        doc.pop("elements", None)
    return notes, problems


# ---------- menus ----------

PRICE_RE = re.compile(r"^[£$€]?\s*(\d{1,4}(?:[.,]\d{1,2})?)\s*(?:[£$€]|p|gbp)?$", re.I)


def clean_price(v, grounding: str) -> Tuple[Optional[str], Optional[str], bool]:
    """Returns (price, currency_symbol, grounded). Prices must appear in what the user (or the imported image) said."""
    if v is None or v == "":
        return None, None, True
    s = str(v).strip()
    m = PRICE_RE.match(s)
    if not m:
        return None, None, False
    num = m.group(1).replace(",", ".")
    sym = next((c for c in s if c in "£$€"), None)
    g = re.sub(r"(?<=\d),(?=\d{1,2}\b)", ".", grounding or "")
    variants = {num, num.rstrip("0").rstrip(".") if "." in num else num}
    if "." in num and num.endswith("0"):
        variants.add(num[:-1])
    if "." not in num:
        variants.add(num + ".00")
    grounded = any(re.search(rf"(?<![\d.]){re.escape(x)}(?![\d])", g) for x in variants)
    return num, sym, grounded


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def _find(items: List[dict], name, key="name") -> Optional[int]:
    n = _norm(name)
    if not n:
        return None
    best, best_score = None, 0.0
    for i, it in enumerate(items):
        m = _norm(it.get(key))
        score = 1.0 if m == n else (0.9 if n in m or m in n else SequenceMatcher(None, n, m).ratio())
        if score > best_score:
            best, best_score = i, score
    return best if best_score >= 0.75 else None


def _clean_item(raw: dict, grounding: str, notes_bad: List[str]) -> Optional[dict]:
    if not isinstance(raw, dict):
        return None
    name = re.sub(r"\s+", " ", str(raw.get("name") or "")).strip()[:80]
    if not name:
        return None
    item = {"name": name}
    desc = re.sub(r"\s+", " ", str(raw.get("description") or "")).strip()[:200]
    if desc:
        item["description"] = desc
    price, _sym, ok = clean_price(raw.get("price"), grounding)
    if price is not None and ok:
        item["price"] = price
    elif raw.get("price") not in (None, ""):
        notes_bad.append(name)
    tags = [t for t in (str(x).lower().strip() for x in (raw.get("tags") or [])) if t in DIET]
    if tags:
        item["tags"] = list(dict.fromkeys(tags))
    return item


def apply_menu_ops(doc: dict, raw, grounding: str) -> Tuple[List[str], List[str]]:
    notes: List[str] = []
    problems: List[str] = []
    if not isinstance(raw, list) or not raw:
        return notes, problems
    menu = copy.deepcopy(doc.get("menu") or {"sections": []})
    secs: List[dict] = menu.setdefault("sections", [])
    unpriced: List[str] = []
    for op in raw[:40]:
        if not isinstance(op, dict):
            continue
        kind = str(op.get("op") or "").lower()
        if kind == "clear":
            if secs:
                secs.clear()
                notes.append("cleared the menu")
            continue
        if kind in ("add_section", "set_section", "add_items"):
            name = re.sub(r"\s+", " ", str(op.get("section") or op.get("name") or "")).strip()[:60]
            if not name:
                problems.append("menu items need a section name")
                continue
            idx = _find(secs, name)
            if idx is None:
                secs.append({"name": name, "items": []})
                idx = len(secs) - 1
                if kind != "add_items" or True:
                    notes.append(f"added the {name} section")
            sec = secs[idx]
            if op.get("note"):
                sec["note"] = str(op["note"]).strip()[:120]
            if kind == "set_section":
                sec["items"] = []
            added = 0
            for it in (op.get("items") or [])[:40]:
                item = _clean_item(it, grounding, unpriced)
                if not item:
                    continue
                j = _find(sec["items"], item["name"])
                if j is None:
                    sec["items"].append(item)
                else:
                    sec["items"][j].update(item)
                added += 1
            if added:
                notes.append(f"added {added} item{'s' if added != 1 else ''} to {sec['name']}")
        elif kind == "update_item":
            sidx = _find(secs, op.get("section")) if op.get("section") else None
            pool = [(sidx, j) for j in range(len(secs[sidx]["items"]))] if sidx is not None else \
                [(si, j) for si, s in enumerate(secs) for j in range(len(s.get("items", [])))]
            names = [secs[si]["items"][j] for si, j in pool]
            k = _find(names, op.get("item"))
            if k is None:
                problems.append(f"couldn't find “{op.get('item')}” on the menu")
                continue
            si, j = pool[k]
            target = secs[si]["items"][j]
            changes = op.get("changes") or {}
            bits = []
            if changes.get("name"):
                target["name"] = str(changes["name"]).strip()[:80]
                bits.append("name")
            if "description" in changes:
                d = str(changes.get("description") or "").strip()[:200]
                if d:
                    target["description"] = d
                else:
                    target.pop("description", None)
                bits.append("description")
            if "price" in changes:
                price, _sym, ok = clean_price(changes.get("price"), grounding)
                if price is None and changes.get("price") in (None, ""):
                    target.pop("price", None)
                    bits.append("price")
                elif price and ok:
                    target["price"] = price
                    bits.append(f"price ({price})")
                else:
                    unpriced.append(target["name"])
            if "tags" in changes:
                tags = [t for t in (str(x).lower() for x in (changes.get("tags") or [])) if t in DIET]
                if tags:
                    target["tags"] = tags
                else:
                    target.pop("tags", None)
                bits.append("dietary tags")
            if bits:
                notes.append(f"updated the {', '.join(bits)} of {target['name']}")
        elif kind == "remove_item":
            done = False
            for s in secs:
                j = _find(s.get("items", []), op.get("item"))
                if j is not None:
                    notes.append(f"removed {s['items'][j]['name']}")
                    s["items"].pop(j)
                    done = True
                    break
            if not done:
                problems.append(f"couldn't find “{op.get('item')}” on the menu")
        elif kind == "remove_section":
            j = _find(secs, op.get("section"))
            if j is None:
                problems.append(f"there's no “{op.get('section')}” section")
            else:
                notes.append(f"removed the {secs[j]['name']} section")
                secs.pop(j)
        elif kind == "rename_section":
            j = _find(secs, op.get("section"))
            new = str(op.get("name") or "").strip()[:60]
            if j is not None and new:
                notes.append(f"renamed {secs[j]['name']} to {new}")
                secs[j]["name"] = new
        elif kind == "move_item":
            src_item, to = None, _find(secs, op.get("to_section"))
            for s in secs:
                j = _find(s.get("items", []), op.get("item"))
                if j is not None:
                    src_item = s["items"].pop(j)
                    break
            if src_item and to is not None:
                secs[to]["items"].append(src_item)
                notes.append(f"moved {src_item['name']} to {secs[to]['name']}")
            elif src_item:
                secs.append({"name": str(op.get("to_section"))[:60], "items": [src_item]})
                notes.append(f"moved {src_item['name']} to a new {op.get('to_section')} section")
        elif kind == "reorder_sections":
            order = [x for x in (op.get("order") or []) if isinstance(x, str)]
            idxs = [i for i in (_find(secs, n) for n in order) if i is not None]
            if idxs:
                rest = [s for i, s in enumerate(secs) if i not in idxs]
                secs[:] = [secs[i] for i in dict.fromkeys(idxs)] + rest
                notes.append("reordered the menu sections")
    menu["sections"] = [s for s in secs if s.get("name")]
    doc["menu"] = menu
    if unpriced:
        problems.append("I left the price blank for " + ", ".join(unpriced[:5]) +
                        (" and others" if len(unpriced) > 5 else "") + " because I can only use prices you've written")
    sym = next((c for c in (grounding or "") if c in "£$€"), None)
    if sym and not doc.get("currency") and any(i.get("price") for s in menu["sections"] for i in s.get("items", [])):
        doc["currency"] = sym
    return notes, problems


def menu_item_count(doc: dict) -> int:
    return sum(len(s.get("items", [])) for s in (doc.get("menu") or {}).get("sections", []))


# ---------- what the assistant can do (shown on request and as tips) ----------

def capabilities_text(doc: dict) -> str:
    menu = is_menu(doc)
    lines = [
        "Here's what I can do. Just ask in your own words:",
        "• **Content:** write or fix any text, " + ("add, rename, reprice or remove menu items and sections" if menu
                                                     else "dates, times, venue, a booking button or a QR code") + ".",
        "• **Layout:** move anything (“title to the top”, “nudge the logo left”), centre or align it, resize it, hide it, rotate it, bring it to the front, lock it.",
        f"• **Style:** {len(PRESETS)} ready-made designs, {len(LAYOUTS)} layouts, {len(PALETTES)} palettes and {len(PAIRINGS)} font pairings, or any colours and fonts you name.",
        "• **Effects:** shadows, outlines, highlights, capitals, letter spacing, gradients, picture backgrounds with blur or darkening.",
        "• **Extras:** badges (“add a FREE ENTRY sticker”), shapes, lines, QR codes.",
        "• **Import:** upload a reference image or an old poster with the paperclip and I'll rebuild it as editable pieces, or use it as the background.",
        "• **Page:** any size from A6 to large banners in Print settings; undo/redo anytime (“undo that”).",
        "• **Print:** ask “is it ready to print?” for a printer's check (resolution, bleed, text size, contrast, ink), then "
        "Print PDF gives a CMYK PDF/X-4 file with vector text, bleed and crop marks.",
        "Tip: click something on the poster to select it, then say “make this bigger”. Drag to move, double-click to edit text.",
    ]
    return "\n".join(lines)
