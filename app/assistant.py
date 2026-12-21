"""Conversation engine for the poster and menu co-designer.

One LLM call per user turn. The model only *interprets* the message into a small, typed change set;
everything else is deterministic code (see design_ops.py for the design operations):

- validation (allow-lists, length caps, ISO dates, 24h times, hex colours, catalogue ids, bounds),
- grounding (links, emails, phone numbers and prices must appear in what the user actually typed),
- merging into the current document (corrections replace, ``null`` removes),
- the reply text, which describes only the changes that were really applied.

This replaces the FYP's client-side regex state machine; see docs/adr/002-conversation-engine.md and
docs/adr/003-design-document.md.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Callable, Dict, List, Optional, Tuple

import design_ops as D

TEMPLATES = list(D.PRESETS)
TEMPLATE_LABELS = {k: v["label"] for k, v in D.PRESETS.items()}

# Content fields and their maximum lengths
CONTENT_FIELDS: Dict[str, int] = {
    "event_title": 120, "tagline": 140, "event_description": 600,
    "date": 10, "end_date": 10, "time": 5, "end_time": 5, "location": 160,
    "organisation_name": 100, "call_to_action": 40,
    "cta_url": 300, "cta_phone": 30, "cta_email": 200,
    "image_url": 500, "logo_url": 500, "alert_text": 120, "footer_note": 300,
}
REQUIRED = ["event_title", "date", "time", "location"]
FIELD_LABELS = {
    "event_title": "title", "tagline": "tagline", "event_description": "description", "date": "date",
    "end_date": "end date", "time": "start time", "end_time": "end time", "location": "venue",
    "organisation_name": "organiser", "call_to_action": "button text", "cta_url": "link",
    "cta_phone": "phone number", "cta_email": "email", "image_url": "image", "logo_url": "logo",
    "alert_text": "banner", "footer_note": "footer note", "menu": "menu items",
}
GROUNDED = {"cta_url", "cta_phone", "cta_email", "image_url", "logo_url"}

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
TITLE_SCALE_STEP, TITLE_SCALE_MIN, TITLE_SCALE_MAX = 1.15, 0.5, 2.5
FONT_WORDS = {"serif", "sans", "display", "default"}
ALIGNS = {"left", "center"}


def _catalogue_text() -> str:
    presets = "\n".join(f"  - {k} (\"{v['label']}\", {v['kind']}): {v['about']}" for k, v in D.PRESETS.items())
    layouts = ", ".join(f"{k}" for k in D.LAYOUTS)
    palettes = ", ".join(D.PALETTES)
    pairings = ", ".join(f"{k} ({v['display']} + {v['text']})" for k, v in D.PAIRINGS.items())
    fonts = ", ".join(D.FONTS)
    return (f"PRESETS (style.template):\n{presets}\n"
            f"LAYOUTS (style.layout): {layouts}\n"
            f"PALETTES (style.palette): {palettes}\n"
            f"FONT PAIRINGS (style.fonts): {pairings}\n"
            f"FONTS (any element font, style.font, style.body_font): {fonts}")


def turn_prompt() -> str:
    return f"""You are the assistant inside a co-design tool for posters, flyers, banners and menus, used by graphic designers,
print shops and event organisers. You interpret ONE user message at a time and output ONLY a JSON object describing
what that message asks to change. Code applies and checks your output, so use exactly the names below.

Output schema (omit keys you don't need):
{{
  "intent": "content" | "style" | "both" | "question" | "help" | "export" | "preflight" | "reset" | "undo" | "redo" | "import" | "other",
  "content": {{ only fields this NEW message sets or changes; null removes a field }},
  "style": {{ design-wide changes }},
  "background": {{ background changes }},
  "elements": [ {{ "target": "...", ...changes to ONE element }} ],
  "add": [ {{ "type": "text|badge|shape|line|qr|image", ... }} ],
  "remove": [ "id of an added element" ],
  "menu": [ menu operations ],
  "import": "rebuild" | "background" | "image" | "logo",
  "template_reason": "ONLY when you set style.template on a new design: one friendly sentence (under 15 words) on why it suits THIS event; use display names",
  "answer": "ONLY for intent=question: 1-3 helpful sentences"
}}

CONTENT fields:
- event_title: the event's (or menu's) actual NAME as the user wrote it. A description of the kind of event is NOT a title:
    "A beginners' pottery workshop" -> no event_title;  "Clay Basics, a pottery workshop" -> "Clay Basics";
    "Moseley Folk presents An Acoustic Evening" -> event_title "An Acoustic Evening", organisation_name "Moseley Folk".
  For a menu, event_title is the menu heading ("Dinner", "Brunch Menu") and organisation_name is the restaurant.
- tagline: short subtitle line. event_description: 1-2 sentences in the user's words; never repeat date/time/venue/links.
  When the user ASKS you to write/suggest a description or tagline, write a short one from the known details (no new facts).
- date / end_date: ISO "YYYY-MM-DD"; resolve relative dates from TODAY; no year -> next future occurrence.
- time / end_time: 24-hour "HH:MM". "7pm" -> "19:00"; "10 till 4" -> "10:00" and "16:00".
- location: venue/address as given. organisation_name: ONLY if an organiser/host/restaurant is named.
- call_to_action: 2-4 word button text; suggest one if a link/phone/email is given without it.
- cta_url, cta_phone, cta_email: copy EXACTLY from the user's message; never invent. To remove the button set all of them to null.
- alert_text: short banner line, only if asked. footer_note: small print (allergens, terms), only if given or asked.
- image_url, logo_url: only when the user gives an image link and says it is a picture/logo.

STYLE (design-wide):
- template: a preset id (below). Choose one when the design has no template yet and the user describes an event or menu.
  For food/drink menus use a menu preset and set kind "menu".
- kind: "poster" | "menu".   layout / palette / fonts: ids from the lists below (change one aspect only).
- accent, background, foreground, panel: hex "#rrggbb" (turn colour names into tasteful hex: navy "#1f2a44", gold "#c9a227").
- theme: "dark" | "light" (when asked for dark/light without naming a design).
- title_size: "larger" | "smaller" | "default".   font: a FONTS name, or "serif"|"sans"|"display"; body_font: a FONTS name.
- align: "left" | "center" (whole design).   details_style: "grid" (labelled) | "lines" (plain lines).

BACKGROUND: {{"gradient": ["#hex","#hex"], "angle": 0-360, "overlay": 0-85 (darkening %), "overlay_colour": "#hex",
  "blur": 0-30, "opacity": 5-100, "fit": "cover"|"contain", "image": "remove" | "original" (the uploaded reference as it was,
  to compare) | "cleaned" (the reference with its text removed), "colour": "#hex", "reset": true}}

ELEMENTS: change one element per entry. target: title | tagline | org | logo | alert | image | details | date | time | venue
  | description | cta | menu | footer | datebig | "selected" (the element the user clicked) | an added element id (e.g. "badge-1";
  imported pieces are "text-N", "image-N" and "lettering-N" = stylised lettering kept as a picture).
  Changes: "place": top-left|top|top-right|left|center|right|bottom-left|bottom|bottom-right|reset (absolute position on the page);
  "move": up|down|left|right with "amount": small|medium|large (nudge); "align": left|center|right (text alignment);
  "size": larger|smaller|much larger|much smaller|reset|"150%"; "colour": "#hex"; "fill": "#hex" (shapes/badges);
  "font": FONTS name or serif|sans|display|script; "weight": light|regular|medium|bold|black; "case": upper|normal|title;
  "spacing": tight|normal|wide|wider; "effect": shadow|outline|highlight|none (+ "effect_colour"); "rotate": degrees;
  "opacity": 5-100; "hidden": true|false; "layer": front|back; "locked": true|false; "width": 5-100 (% of page);
  "text": new text (added text/badge elements only); "reset": true (undo all custom changes to that element).
  "centre the title" = align center. "put the title in the middle of the page" = place center. "move it up a bit" = move up small.

ADD: {{"type": "text", "text": "...", "place": ..., "size": "small|medium|large", "colour": "#hex", "font": ...}}
     {{"type": "badge", "text": "FREE ENTRY", "place": "top-right", "fill": "#hex", "rotate": 10}}   (round sticker)
     {{"type": "shape", "shape": "rectangle|circle|band", "place": ..., "fill": "#hex", "width": %, "height": %}}
     {{"type": "line", "place": ..., "width": %}}   {{"type": "qr", "text": "link (optional: defaults to the button link)"}}
REMOVE: ids of ADDED elements (see ELEMENTS on the design). To remove text content use content null instead.

MENU operations (for menus):
  {{"op": "add_section", "section": "Starters", "items": [{{"name": "...", "description": "...", "price": "6.50", "tags": ["v","vg","gf","df","n","h"]}}]}}
  {{"op": "add_items", "section": "Mains", "items": [...]}}   {{"op": "set_section", "section": "...", "items": [...]}} (replace all items)
  {{"op": "update_item", "item": "Soup", "section": "(optional)", "changes": {{"price": "7", "name": "...", "description": "...", "tags": [...]}}}}
  {{"op": "remove_item", "item": "..."}}  {{"op": "remove_section", "section": "..."}}  {{"op": "rename_section", "section": "...", "name": "..."}}
  {{"op": "move_item", "item": "...", "to_section": "..."}}  {{"op": "reorder_sections", "order": ["...", "..."]}}  {{"op": "clear"}}
  Tags: v vegetarian, vg vegan, gf gluten free, df dairy free, n nuts, h spicy. Prices ONLY as written by the user; never invent prices.

IMPORT: when PENDING UPLOAD is yes and the user says what to do with the picture: "rebuild"/"make it editable"/"copy this design"
  -> "rebuild"; "use it as the background" -> "background"; "add it as a picture" -> "image"; "it's our logo" -> "logo". intent "import".

{_catalogue_text()}

Rules:
- Include ONLY what the new message asks for. Never repeat values already on the design.
- Corrections ("actually it's the 21st") replace the old value. Never invent facts, prices, links or phone numbers.
- "this"/"it"/"that" with a SELECTED ELEMENT means that element. A colour, size or font request about it changes ONLY that
  element (an "elements" entry with target "selected"): never the palette, colour_scheme or template.
- When the user gives the words of a "lettering-N" picture (e.g. "the script says Midnight Jazz, it's the title"): set that
  content field, give its element the lettering's x/y/w from the design, and remove "lettering-N".
- A short reply like "yes" answers the assistant's previous message: act on that question.
- "what can you do?", "help" -> intent "help". A specific question ("what templates/palettes/fonts are there?",
  "is this readable?") -> intent "question" with a direct "answer" (name the options from the lists below).
- "undo"/"go back" -> "undo"; "redo" -> "redo". "download"/"export"/"save it" -> "export". "is it ready to print?"/"check it for print" -> "preflight". "start again"/"new design" -> "reset".
"""


def _compact_doc(doc: dict) -> dict:
    visible = {k: v for k, v in doc.items() if k in CONTENT_FIELDS or k in (
        "template", "kind", "layout", "palette", "fonts", "font", "body_font", "colour_scheme", "title_scale", "align",
        "details_style", "currency")}
    if doc.get("background"):
        visible["background"] = {k: v for k, v in doc["background"].items() if k != "image"} | (
            {"image": "yes"} if doc["background"].get("image") else {})
    if doc.get("elements"):
        visible["elements"] = {k: {kk: vv for kk, vv in v.items() if kk not in ("x", "y", "fs", "src")}
                               for k, v in doc["elements"].items() if v}
    if doc.get("menu"):
        visible["menu"] = doc["menu"]
    return visible


def build_user_text(message: str, poster: dict, last_assistant: str, today: dt.date,
                    selected: Optional[str] = None, pending_import: bool = False) -> str:
    sel = f"{selected} ({D.element_label(selected, poster)})" if selected else "(none)"
    return (
        f"TODAY: {today.isoformat()} ({today.strftime('%A')})\n"
        f"CURRENT DESIGN: {json.dumps(_compact_doc(poster), ensure_ascii=False)}\n"
        f"SELECTED ELEMENT: {sel}\n"
        f"PENDING UPLOAD: {'yes' if pending_import else 'no'}\n"
        f"ASSISTANT'S PREVIOUS MESSAGE: {last_assistant or '(none)'}\n"
        f"USER'S NEW MESSAGE: {message}"
    )


# ---------- validation ----------

def _clean_str(v, cap: int) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        v = str(v)
    if not isinstance(v, str):
        return None
    v = re.sub(r"\s+", " ", v).strip()
    return v[:cap] if v else None


def _iso_date(v: str) -> Optional[str]:
    try:
        return dt.date.fromisoformat(v).isoformat()
    except ValueError:
        return None


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def is_grounded(field: str, value: str, user_text: str) -> bool:
    """Links, emails and phone numbers must come from the user, never from the model."""
    low = (user_text or "").lower()
    if field == "cta_phone":
        d = _digits(value)
        return len(d) >= 6 and d[-6:] in _digits(user_text)
    if field == "cta_email":
        return value.lower() in low
    stripped = re.sub(r"^https?://", "", value.strip().lower()).rstrip("/")
    stripped = re.sub(r"^www\.", "", stripped)
    return bool(stripped) and stripped in low


def normalise_url(v: str) -> Optional[str]:
    v = v.strip()
    if not re.match(r"^(https?://)?[\w.-]+\.[a-z]{2,}(/\S*)?$", v, flags=re.I):
        return None
    return v if re.match(r"^https?://", v, flags=re.I) else "https://" + v


def validate_content(raw: dict, user_text: str) -> Tuple[Dict[str, Optional[str]], List[str]]:
    """Returns (changes, rejected) where a value of None means 'remove this field'."""
    changes: Dict[str, Optional[str]] = {}
    rejected: List[str] = []
    if not isinstance(raw, dict):
        return changes, rejected
    for field, value in raw.items():
        if field not in CONTENT_FIELDS:
            continue
        if value is None or (isinstance(value, str) and value.strip().lower() in ("", "null", "none")):
            changes[field] = None
            continue
        v = _clean_str(value, CONTENT_FIELDS[field] if field not in ("date", "end_date", "time", "end_time") else 40)
        if v is None:
            continue
        if field in ("date", "end_date"):
            v = _iso_date(v)
            if v is None:
                rejected.append(field)
                continue
        elif field in ("time", "end_time"):
            if not TIME_RE.match(v):
                rejected.append(field)
                continue
        elif field in ("cta_url", "image_url", "logo_url"):
            v = normalise_url(v) if v else None
            if v is None:
                rejected.append(field)
                continue
        elif field == "cta_email" and not re.match(r"^[\w.+-]+@[\w-]+\.[\w.-]+$", v):
            rejected.append(field)
            continue
        if field in GROUNDED and not is_grounded(field, v, user_text):
            rejected.append(field)
            continue
        changes[field] = v
    return changes, rejected


def validate_style(raw: dict, poster: dict) -> Dict[str, object]:
    out: Dict[str, object] = {}
    if not isinstance(raw, dict):
        return out
    t = str(raw.get("template") or "").strip().lower()
    if t in ("dark", "dark mode", "dark_mode"):
        t = "dark_mode"
    tid = D.match_id(t, D.PRESETS) if t else None
    if tid:
        out["template"] = tid
    theme = str(raw.get("theme") or "").lower()
    current = poster.get("template")
    if "template" not in out and theme in ("dark", "light"):
        if D.is_menu(poster):
            out["palette_theme"] = "chalk" if theme == "dark" else "warm-paper"
        elif theme == "dark" and current != "dark_mode":
            out["template"] = "dark_mode"
        elif theme == "light" and current == "dark_mode":
            out["template"] = poster.get("previous_template") or "minimal"
    colours = {}
    for k in ("accent", "background", "foreground"):
        v = str(raw.get(k) or "").strip()
        if D.HEX_RE.match(v):
            colours[k] = v.lower()
    if colours:
        out["colours"] = colours
    size = str(raw.get("title_size") or "").lower()
    scale = float(poster.get("title_scale") or 1.0)
    if size in ("larger", "bigger"):
        out["title_scale"] = round(min(scale * TITLE_SCALE_STEP, TITLE_SCALE_MAX), 3)
    elif size == "smaller":
        out["title_scale"] = round(max(scale / TITLE_SCALE_STEP, TITLE_SCALE_MIN), 3)
    elif size == "default":
        out["title_scale"] = 1.0
    font = str(raw.get("font") or "").lower()
    if font in FONT_WORDS:
        out["font"] = font
    align = str(raw.get("align") or "").lower().replace("centre", "center")
    if align in ALIGNS:
        out["align"] = align
    return out


# ---------- merge + reply ----------

def apply_changes(poster: dict, content: dict, style: dict) -> Tuple[dict, List[str], List[str]]:
    """Content fields + the core style keys. Returns (new_poster, changed_content_fields, style_messages)."""
    new = dict(poster)
    changed: List[str] = []
    for k, v in content.items():
        if v is None:
            if k in new:
                new.pop(k)
                changed.append(k)
        elif new.get(k) != v:
            new[k] = v
            changed.append(k)
    notes: List[str] = []
    if "template" in style and style["template"] != new.get("template"):
        if new.get("template") and new.get("template") != "dark_mode":
            new["previous_template"] = new["template"]
        new["template"] = style["template"]
        for k in ("layout", "palette", "fonts"):   # a preset is a complete look
            new.pop(k, None)
        new["kind"] = D.PRESETS[style["template"]]["kind"]
        notes.append(f"switched to the {TEMPLATE_LABELS[style['template']]} template")
    if "palette_theme" in style and new.get("palette") != style["palette_theme"]:
        new["palette"] = style["palette_theme"]
        notes.append(f"switched to the {D.PALETTES[style['palette_theme']]['label']} palette")
    if "colours" in style:
        scheme = dict(new.get("colour_scheme") or {}) if isinstance(new.get("colour_scheme"), dict) else {}
        scheme.update(style["colours"])
        new["colour_scheme"] = scheme
        notes.append("updated the colours (" + ", ".join(f"{k} {v}" for k, v in style["colours"].items()) + ")")
    if "title_scale" in style and style["title_scale"] != new.get("title_scale", 1.0):
        bigger = style["title_scale"] > float(new.get("title_scale") or 1.0)
        new["title_scale"] = style["title_scale"]
        notes.append("made the title " + ("larger" if bigger else "smaller"))
    if "font" in style and style["font"] != new.get("font"):
        new["font"] = style["font"]
        notes.append("changed the typeface" if style["font"] != "default" else "restored the template's typeface")
    if "align" in style and style["align"] != new.get("align"):
        new["align"] = style["align"]
        notes.append(f"{'centred' if style['align'] == 'center' else 'left-aligned'} the text")
    return new, changed, notes


def missing_fields(poster: dict) -> List[str]:
    if D.is_menu(poster):
        return [] if D.menu_item_count(poster) else ["menu"]
    return [f for f in REQUIRED if not poster.get(f)]


def _join(items: List[str]) -> str:
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def pretty_date(iso: str) -> str:
    d = dt.date.fromisoformat(iso)
    return f"{d.strftime('%A')} {d.day} {d.strftime('%B %Y')}"


def _sentence(s: str) -> str:
    s = s.strip()
    return (s[0].upper() + s[1:] + ("" if s.endswith((".", "!", "?")) else ".")) if s else ""


def compose_reply(intent: str, poster: dict, changed: List[str], removed: List[str], style_notes: List[str],
                  reason: str, answer: str, new_template: bool, rejected: List[str],
                  design_notes: Optional[List[str]] = None, problems: Optional[List[str]] = None) -> str:
    parts: List[str] = []
    design_notes = design_notes or []
    problems = problems or []
    if intent == "question" and answer:
        parts.append(answer.strip())
    if new_template and poster.get("template"):
        label = TEMPLATE_LABELS.get(poster["template"], poster["template"])
        article = "an" if label[0] in "AEIOU" else "a"
        parts.append(f"I've started {article} **{label}** design." + (f" {tidy_reason(reason)}" if tidy_reason(reason) else ""))
        style_notes = [n for n in style_notes if not n.startswith("switched to the")]
    added = [FIELD_LABELS[f] for f in changed if f not in removed]
    if added:
        detail = ""
        if "date" in changed and poster.get("date"):
            detail = f" (date: {pretty_date(poster['date'])})"
        parts.append(f"Updated the {_join(added)}{detail}.")
    if removed:
        parts.append(f"Removed the {_join([FIELD_LABELS[f] for f in removed])}.")
    notes = style_notes + design_notes
    if notes:
        parts.append(_sentence(_join(notes)))
    if rejected:
        parts.append(f"I left the {_join([FIELD_LABELS[f] for f in dict.fromkeys(rejected)])} unchanged because I "
                     "couldn't read it reliably. Could you type it exactly as it should appear?")
    if problems:
        parts.append("I couldn't do everything: " + "; ".join(dict.fromkeys(problems)) + ".")
    if not parts and intent not in ("question",):
        parts.append("I didn't catch any changes in that. You can give event details (\"Jazz Night, Friday 5 Feb, "
                     "8pm, The Lamp\"), ask for a change (\"move the title to the top\", \"use a navy accent\"), "
                     "or ask \"what can you do?\".")
    miss = missing_fields(poster)
    if poster.get("template") and miss and intent not in ("question",):
        parts.append(f"Still needed: {_join([FIELD_LABELS[f] for f in miss])}.")
    elif poster.get("template") and not miss and (changed or notes):
        if D.is_menu(poster):
            parts.append("Ask for any change, or download when you're happy.")
        elif not poster.get("cta_url") and not poster.get("cta_phone") and not poster.get("cta_email") \
                and "cta_url" not in changed:
            parts.append("Everything essential is there. Want a booking link or contact button?")
        else:
            parts.append("Everything essential is there. Ask for any change, or download when you're happy.")
    return "\n".join(parts)


def tidy_reason(reason: str) -> str:
    """Model-written reasons: swap internal ids for display names, sentence-case, end with a full stop."""
    r = re.sub(r"\s+", " ", reason or "").strip()
    for tid, label in sorted(TEMPLATE_LABELS.items(), key=lambda kv: -len(kv[0])):
        r = re.sub(rf"\b{re.escape(tid)}\b", label, r, flags=re.I)
    r = re.sub(r"\bdark mode\b", "Dark", r, flags=re.I)
    if len(r.split()) < 4:
        return ""
    r = r[0].upper() + r[1:]
    return r if r.endswith((".", "!", "?")) else r + "."


# Feature-discovery chips: show what the assistant can do, in context (the user asked for features to be
# offered through the assistant rather than toolbar buttons)
def suggestions_for(poster: dict, turn: int = 0) -> List[str]:
    if not poster.get("template"):
        return ["A Friday jazz night at a café", "A dinner menu for a small bistro",
                "A charity bake sale at the community centre", "What can you do?"]
    if missing_fields(poster):
        return ["What can you do?"] if turn % 3 == 2 else []
    if D.is_menu(poster):
        pool = ["Add a desserts section", "Make the prices bold", "Use the Chalkboard menu design",
                "Add an allergen note at the bottom", "Try two columns", "Mark the vegan dishes"]
    else:
        pool = ["Move the title to the top", "Add a QR code for the link" if poster.get("cta_url") else "Add a booking link",
                "Add a FREE ENTRY badge", "Try the Gallery design", "Use a forest palette", "Put the title in a script font",
                "Add a subtle gradient background", "Make the tagline a highlight"]
    if not poster.get("event_description") and not D.is_menu(poster):
        pool.insert(0, "Write a short description for me")
    start = turn % len(pool)
    picks = (pool[start:] + pool[:start])[:3]
    if turn >= 3 and turn % 2:
        picks = picks[:2] + ["Is it ready to print?"]
    return picks


_QUICK = [
    (re.compile(r"^(undo|undo (that|it|this|the last (change|thing))|go back|take (that|it) back)[.!]*$", re.I), "undo"),
    (re.compile(r"^(redo|redo (that|it))[.!]*$", re.I), "redo"),
    (re.compile(r"^(help|what can you do\??|what else can you do\??|what are my options\??)[.!]*$", re.I), "help"),
    (re.compile(r"^(preflight|print check|check (it|this|the (design|poster|menu|flyer|banner))( for print(ing)?)?"
                r"|(is|are) (it|this|that|the (design|poster|menu|flyer|banner)) (ready|ok|okay|good|fine) (to|for) print(ing)?"
                r"|(can|could) (i|we) print (it|this)( now)?|ready (to|for) print)[.!?]*$", re.I), "preflight"),
]


# Plain colour names for "make this red" on a selection (print-friendly shades, not the harsh CSS primaries)
COLOUR_WORDS = {"red": "#c0392b", "dark red": "#8e1b1b", "orange": "#e67e22", "yellow": "#f1c40f", "gold": "#c9a227",
                "green": "#2e7d32", "dark green": "#1b4d2e", "teal": "#00897b", "blue": "#1f5fbf", "navy": "#1b2a4a",
                "light blue": "#5dade2", "purple": "#6a3d9a", "pink": "#d63384", "brown": "#6d4c41",
                "black": "#111111", "white": "#ffffff", "grey": "#757575", "gray": "#757575", "cream": "#f3e9d2"}
_SEL_COLOUR = re.compile(r"^(?:please\s+)?(?:make|turn|colou?r|change)\s+(?:this|it|that|the selection)(?:\s+text)?\s+"
                         r"(?:to\s+|in\s+)?(dark red|dark green|light blue|[a-z]+|#[0-9a-f]{6})(?:\s+please)?[.!]*$", re.I)


def _selection_colour(message: str, selected: Optional[str]) -> Optional[dict]:
    """'make this red' with a selection is unambiguous: an element colour op, no model call (the model sometimes
    recoloured the whole palette instead)."""
    if not selected:
        return None
    m = _SEL_COLOUR.match(message.strip())
    if not m:
        return None
    word = m.group(1).lower()
    hexv = word if word.startswith("#") else COLOUR_WORDS.get(word)
    if not hexv:
        return None
    return {"intent": "style", "elements": [{"target": "selected", "colour": hexv}]}


def _quick_intent(message: str) -> Optional[str]:
    m = message.strip().lower()
    return next((intent for rx, intent in _QUICK if rx.match(m)), None)


FIELD_TO_ELEMENT = {"event_title": "title", "tagline": "tagline", "organisation_name": "org", "event_description": "description",
                    "call_to_action": "cta", "footer_note": "footer", "alert_text": "alert", "location": "venue"}


def _retype_lettering(doc: dict, before: dict, set_fields: List[str]) -> None:
    """When a lettering picture is replaced by typed text in the same turn, the text takes its place and size."""
    gone = [k for k in before if k not in (doc.get("elements") or {})]
    targets = [FIELD_TO_ELEMENT[f] for f in set_fields if f in FIELD_TO_ELEMENT]
    if not gone or not targets:
        return
    els = doc.setdefault("elements", {})
    for k, el_id in zip(gone, targets):
        g = before[k]
        cur = dict(els.get(el_id) or {})
        if any(c in cur for c in ("x", "y", "place")):
            continue
        cur.update({c: g[c] for c in ("x", "y", "w") if c in g})
        if g.get("h"):
            cur["fs"] = round(min(0.3, g["h"] * 0.7), 4)     # cap height of the lettering ~ 70% of its box
        els[el_id] = cur


def run_turn(call: Callable[[str, str], dict], message: str, poster: Optional[dict], last_assistant: str = "",
             today: Optional[dt.date] = None, selected: Optional[str] = None, pending_import: bool = False,
             turn: int = 0) -> dict:
    """Interpret one user message and return the updated design plus a reply. `call(system, user) -> dict`."""
    poster = dict(poster or {})
    today = today or dt.date.today()
    message = (message or "").strip()[:2000]
    # Unambiguous commands are answered without a model call (saves the shared free quota and can't be misread)
    quick = _quick_intent(message)
    sel_colour = None if quick else _selection_colour(message, selected)
    result = {"intent": quick} if quick else sel_colour or call(
        turn_prompt(), build_user_text(message, poster, last_assistant, today, selected, pending_import))
    intent = str(result.get("intent") or "other").lower()
    base = {"changed": [], "action": None, "intent": intent}

    if intent == "reset":
        return {**base, "reply": "Started a fresh design. Describe your event or menu and I'll suggest a design.",
                "poster": {}, "missing": [], "suggestions": suggestions_for({})}
    if intent in ("undo", "redo"):
        return {**base, "reply": "Undone." if intent == "undo" else "Redone.", "poster": poster, "action": intent,
                "missing": missing_fields(poster), "suggestions": suggestions_for(poster, turn)}
    if intent == "preflight":
        return {**base, "reply": "Checking your design the way a printer would: resolution, bleed, text size and position, "
                                 "contrast against what's actually behind each word, and ink coverage…",
                "poster": poster, "action": "preflight", "missing": missing_fields(poster), "suggestions": []}
    if intent == "help":
        return {**base, "reply": D.capabilities_text(poster), "poster": poster,
                "missing": missing_fields(poster), "suggestions": suggestions_for(poster, turn)}
    imp = str(result.get("import") or "").lower()
    if pending_import and imp in ("rebuild", "background", "image", "logo"):
        words = {"rebuild": "Rebuilding your image as editable elements. This takes a few seconds…",
                 "background": "Using your image as the background.", "image": "Adding your image to the design.",
                 "logo": "Using your image as the logo."}
        return {**base, "intent": "import", "reply": words[imp], "poster": poster, "action": "import:" + imp,
                "missing": missing_fields(poster), "suggestions": []}

    grounding_text = message + " " + " ".join(str(poster.get(f, "")) for f in GROUNDED)
    content, rejected = validate_content(result.get("content") or {}, grounding_text)
    if content.get("call_to_action", "") is None:   # the button is one unit: text + where it points
        for f in ("cta_url", "cta_phone", "cta_email"):
            if f not in content and poster.get(f):
                content[f] = None
    raw_style = result.get("style") or {}
    style = validate_style(raw_style, poster)
    design, problems = D.validate_design(raw_style, poster)
    had_template = bool(poster.get("template"))
    menu_ops = result.get("menu") or []
    wants_menu = design.get("kind") == "menu" or bool(menu_ops)
    if not had_template and "template" not in style and (any(v for v in content.values()) or menu_ops):
        style["template"] = "menu_classic" if wants_menu else "minimal"   # safe defaults
    new_poster, changed, style_notes = apply_changes(poster, content, style)
    design_notes = D.apply_design(new_poster, {k: v for k, v in design.items() if k != "colours"})
    if design.get("colours"):
        scheme = dict(new_poster.get("colour_scheme") or {}) if isinstance(new_poster.get("colour_scheme"), dict) else {}
        scheme.update(design["colours"])
        new_poster["colour_scheme"] = scheme
        design_notes.append("updated the panel colour")
    bg, p = D.validate_background(result.get("background") or {}, message)
    problems += p
    design_notes += D.apply_background(new_poster, bg)
    if menu_ops:
        menu_grounding = message + " " + json.dumps(poster.get("menu") or {})
        n, p = D.apply_menu_ops(new_poster, menu_ops, menu_grounding)
        design_notes += n
        problems += p
        if not D.is_menu(new_poster):
            new_poster["kind"] = "menu"
    ops, p = D.validate_element_ops(result.get("elements") or [], new_poster, selected)
    problems += p
    design_notes += D.apply_element_ops(new_poster, ops)
    adds, p = D.validate_additions(result.get("add") or [], new_poster, grounding_text)
    problems += p
    design_notes += D.apply_additions(new_poster, adds)
    lettering_geo = {k: dict(v) for k, v in (new_poster.get("elements") or {}).items()
                     if k.startswith("lettering-") and isinstance(v, dict)}
    n, p = D.apply_removals(new_poster, result.get("remove") or [], selected)
    design_notes += n
    problems += p
    _retype_lettering(new_poster, lettering_geo, [f for f in changed if content.get(f)])

    removed = [f for f, v in content.items() if v is None and f in changed]
    new_template = not had_template and bool(new_poster.get("template"))
    reply = compose_reply(intent, new_poster, changed, removed, style_notes,
                          str(result.get("template_reason") or "") if "template" in style else "",
                          str(result.get("answer") or ""), new_template, rejected, design_notes, problems)
    action = "export" if intent == "export" else None
    if action and not changed and not style_notes and not design_notes:
        reply = "Downloading your design now."
    if pending_import and intent != "import" and not changed and not style_notes and not design_notes:
        reply = ("What should I do with the image you uploaded? I can **rebuild it as an editable design**, "
                 "use it as the **background**, add it as a **picture**, or use it as your **logo**.")
    return {
        "reply": reply, "poster": new_poster,
        "changed": changed + (["style"] if style_notes or design_notes else []),
        "missing": missing_fields(new_poster) if new_poster.get("template") else REQUIRED,
        "intent": intent, "action": action, "suggestions": suggestions_for(new_poster, turn),
    }


# ---------- image import: role assignment for OCR text blocks ----------

def import_prompt() -> str:
    return """You turn text read (by OCR) from a poster, flyer or menu image into a structured design.
You receive numbered text blocks with their position (x, y, w, h as fractions of the page) and relative size.
Output ONLY JSON:
{
  "kind": "poster" | "menu",
  "roles": [{"i": 0, "role": "org|title|tagline|when|venue|description|cta|footer|alert|menu|other"}],
  "content": { content fields parsed from the text (same rules as the co-design tool: event_title, tagline, date ISO,
               time 24h, end_time, location, organisation_name, event_description, call_to_action, cta_url, cta_phone,
               cta_email, footer_note) },
  "menu": [ {"op": "add_section", "section": "...", "items": [{"name": "...", "description": "...", "price": "...", "tags": [...]}]} ]
}
Rules:
- Use the text exactly as read; fix only obvious OCR mistakes (e.g. "0" for "O" in words). Never add facts, links or prices.
- The biggest text near the top/middle is usually the title. A block with both a date and a time is role "when".
- Blocks that are menu sections, dishes or prices belong to role "menu" and go in the "menu" operations (kind "menu").
- Text that fits no field (slogans, extra lines) is role "other".
- TODAY is given for resolving dates without a year (use the next future occurrence)."""


def build_import_text(blocks: List[dict], today: dt.date, note: str = "") -> str:
    lines = [f"TODAY: {today.isoformat()}"]
    if note:
        lines.append(f"USER NOTE: {note[:300]}")
    for b in blocks:
        lines.append(f"[{b['i']}] x={b['x']:.2f} y={b['y']:.2f} w={b['w']:.2f} h={b['h']:.2f} size={b.get('size', 0):.3f}: {b['text']}")
    return "\n".join(lines)


ROLE_TO_FIELD = {"org": "organisation_name", "title": "event_title", "tagline": "tagline", "venue": "location",
                 "description": "event_description", "cta": "call_to_action", "footer": "footer_note", "alert": "alert_text"}


def run_import(call: Callable[[str, str], dict], blocks: List[dict], today: Optional[dt.date] = None, note: str = "",
               background: Optional[dict] = None, objects: Optional[List[dict]] = None,
               colours: Optional[dict] = None) -> dict:
    """Build an editable design from OCR blocks: content fields + one positioned element per block."""
    today = today or dt.date.today()
    blocks = [b for b in blocks if isinstance(b, dict) and str(b.get("text") or "").strip()][:80]
    for i, b in enumerate(blocks):
        b["i"] = i
        b["text"] = re.sub(r"\s+", " ", str(b["text"])).strip()[:400]
        for k in ("x", "y", "w", "h", "size"):
            b[k] = max(0.0, min(1.0, float(b.get(k) or 0)))
    result = call(import_prompt(), build_import_text(blocks, today, note)) if blocks else {}
    all_text = " ".join(b["text"] for b in blocks) + " " + note
    content, rejected = validate_content(result.get("content") or {}, all_text)
    content = {k: v for k, v in content.items() if v is not None}
    is_menu_doc = str(result.get("kind") or "").lower() == "menu" or bool(result.get("menu"))
    doc: dict = {**content, "kind": "menu" if is_menu_doc else "poster",
                 "template": "menu_classic" if is_menu_doc else "minimal"}
    if not is_menu_doc:
        doc["layout"] = "free"
        doc["details_style"] = "lines"
    if colours:
        scheme = {k: v.lower() for k, v in colours.items() if k in ("background", "foreground", "accent") and D.HEX_RE.match(str(v))}
        if scheme:
            doc["colour_scheme"] = scheme
    els: Dict[str, dict] = {}
    roles = {}
    for r in result.get("roles") or []:
        if isinstance(r, dict) and isinstance(r.get("i"), int) and 0 <= r["i"] < len(blocks):
            roles[r["i"]] = str(r.get("role") or "other").lower()
    used_roles = set()
    for b in blocks:
        role = roles.get(b["i"], "other")
        if role == "menu" and is_menu_doc:
            continue
        geo = {"x": round(b["x"], 4), "y": round(b["y"], 4), "w": round(min(1.0, b["w"] * 1.08 + 0.01), 4)}
        if b.get("size"):
            geo["fs"] = round(b["size"], 4)
        if D.HEX_RE.match(str(b.get("colour") or "")):
            geo["colour"] = b["colour"].lower()
        if D.HEX_RE.match(str(b.get("plate") or "")):
            geo["fill_plate"] = b["plate"].lower()
        if b.get("align") in ("left", "center", "right"):
            geo["align"] = b["align"]
        try:
            rot = float(b.get("rotate") or 0)
        except (TypeError, ValueError):
            rot = 0.0
        if 2 <= abs(rot) <= 60:
            geo["rotate"] = round(rot)
        field = ROLE_TO_FIELD.get(role)
        el_id = {"when": "when", "venue": "venue"}.get(role, None) or (
            {"org": "org", "title": "title", "tagline": "tagline", "description": "description", "cta": "cta",
             "footer": "footer", "alert": "alert"}.get(role))
        when_ok = role != "when" or doc.get("date") or doc.get("time")
        if el_id and el_id not in used_roles and when_ok:
            if is_menu_doc:
                geo = {k: v for k, v in geo.items() if k in ("colour",)}   # menus are re-flowed into a menu layout
            if geo.get("fill_plate"):                                     # a button/label plate stays with its text
                geo["fill"] = geo.pop("fill_plate")
                if el_id != "cta":
                    geo["h"] = round(b["h"], 4)
            if geo:
                els[el_id] = geo
            used_roles.add(el_id)
            if field and not doc.get(field):
                doc[field] = b["text"][:CONTENT_FIELDS[field]]
        elif role != "menu" or not is_menu_doc:
            plate = geo.pop("fill_plate", None)
            if plate and b.get("shape") == "circle":                     # a round sticker: rebuild it as a badge
                n = sum(1 for k in els if k.startswith("badge-")) + 1
                els[f"badge-{n}"] = {"type": "badge", "text": b["text"][:60], **geo, "fill": plate, "h": round(b["h"], 4),
                                     "w": round(b["w"], 4)}
                continue
            n = sum(1 for k in els if k.startswith("text-")) + 1
            el = {"type": "text", "text": b["text"][:200], **geo}
            if plate:
                el.update(fill=plate, h=round(b["h"], 4), w=round(b["w"], 4))
                if b.get("shape") == "rounded":
                    el["radius"] = round(min(0.5 * b["h"], 0.25 * b["h"]), 4)
            els[f"text-{n}"] = el
    lettering, n_obj = [], 0
    for o in (objects or [])[:24]:
        if not (isinstance(o, dict) and str(o.get("src") or "").startswith("asset:")):
            continue
        geo = {k: round(max(0.0, min(1.0, float(o.get(k) or 0))), 4) for k in ("x", "y", "w", "h")}
        if o.get("lettering"):          # stylised letters kept as a picture of the original lettering
            lettering.append(re.sub(r"[^\w &'.,!-]", "", str(o.get("guess") or ""))[:40].strip())
            els[f"lettering-{len(lettering)}"] = {"type": "image", "src": o["src"], **geo}
        else:
            n_obj += 1
            els[f"image-{n_obj}"] = {"type": "image", "src": o["src"], **geo}
    if els:
        doc["elements"] = els
    if is_menu_doc:
        D.apply_menu_ops(doc, result.get("menu") or [], all_text)
    if background and str(background.get("image") or "").startswith("asset:"):
        doc["background"] = {"image": background["image"], "fit": "cover"}
        doc["import"] = {"cleaned": background["image"]}
        if str(background.get("original") or "").startswith("asset:"):
            doc["import"]["original"] = background["original"]
    found = [FIELD_LABELS[f] for f in CONTENT_FIELDS if doc.get(f)]
    n_text = len([k for k in els if not k.startswith(("image-", "lettering-"))])
    reply = (f"I rebuilt your image as an editable {'menu' if is_menu_doc else 'design'}: "
             f"{n_text} text element{'s' if n_text != 1 else ''}"
             + (f", {n_obj} cut-out object{'s' if n_obj != 1 else ''}" if n_obj else "")
             + (", and a cleaned background with the text removed" if background else "") + ". ")
    if found:
        reply += f"I read the {_join(found)}. "
    if is_menu_doc:
        reply += f"The menu has {D.menu_item_count(doc)} items in a Classic menu layout using your colours. "
    reply += ("Fonts can't be detected from an image, so I used a close default: ask for any font by name. "
              "Click any element to select it, or ask me to move, restyle or rewrite it.")
    if lettering:
        shown = [f"“{g}”" for g in lettering if len(g) >= 2][:3]
        reply += (f" {len(lettering)} piece{'s' if len(lettering) != 1 else ''} of stylised lettering "
                  f"{'were' if len(lettering) != 1 else 'was'} kept as {'pictures' if len(lettering) != 1 else 'a picture'} "
                  f"of the original letters{(' (I read ' + ', '.join(shown) + '?)') if shown else ''}: tell me the exact "
                  "words if you want them as editable text.")
    doubtful = [b["text"] for b in blocks if float(b.get("conf") or 100) < 75][:3]
    if doubtful:
        reply += " Please check " + ", ".join(f"“{t[:30]}”" for t in doubtful) + ": I wasn't sure I read it right."
    if rejected:
        reply += f" I couldn't read the {_join([FIELD_LABELS[f] for f in rejected])} reliably, so please type it."
    return {"reply": reply, "poster": doc, "missing": missing_fields(doc), "suggestions": suggestions_for(doc)}
