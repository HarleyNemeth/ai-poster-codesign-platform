"""Conversation engine for the poster co-designer.

One LLM call per user turn. The model only *interprets* the message into a small, typed change
set (content fields + style changes); everything else is deterministic code:

- validation (field allow-list, length caps, ISO dates, 24h times, hex colours, template enum),
- grounding (links, emails and phone numbers must appear in what the user actually typed),
- merging into the current poster (corrections replace, ``null`` removes),
- the reply text, which describes only the changes that were really applied.

This replaces the FYP's client-side regex state machine (keyword refine detection, forced
government question, whole-conversation re-extraction), whose failure modes are documented in
docs/ASSESSMENT.md and docs/PROGRESS.md.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Callable, Dict, List, Optional, Tuple

TEMPLATES = ["minimal", "modern", "vibrant", "corporate", "government", "dark_mode"]
TEMPLATE_LABELS = {
    "minimal": "Minimal", "modern": "Editorial", "vibrant": "Bold", "corporate": "Corporate",
    "government": "Public notice", "dark_mode": "Dark",
}
TEMPLATE_GUIDE = """- minimal ("Minimal"): clean, typographic; community events, meetups, talks, anything where clarity matters most.
- modern ("Editorial"): elegant serif; workshops, courses, exhibitions, cultural and arts events, dinners.
- vibrant ("Bold"): loud colour, condensed display type; festivals, parties, gigs, markets, sales, campaigns.
- corporate ("Corporate"): structured two-column; careers fairs, recruitment, conferences, networking, business.
- government ("Public notice"): plain public-sector style; councils, NHS, schools, official information.
- dark_mode ("Dark"): dark background; tech, gaming, online launches, night-time events, clubs."""

# Content fields and their maximum lengths
CONTENT_FIELDS: Dict[str, int] = {
    "event_title": 120, "tagline": 140, "event_description": 600,
    "date": 10, "end_date": 10, "time": 5, "end_time": 5, "location": 160,
    "organisation_name": 100, "call_to_action": 40,
    "cta_url": 300, "cta_phone": 30, "cta_email": 200,
    "image_url": 500, "logo_url": 500, "alert_text": 120,
}
REQUIRED = ["event_title", "date", "time", "location"]
FIELD_LABELS = {
    "event_title": "title", "tagline": "tagline", "event_description": "description", "date": "date",
    "end_date": "end date", "time": "start time", "end_time": "end time", "location": "venue",
    "organisation_name": "organiser", "call_to_action": "button text", "cta_url": "link",
    "cta_phone": "phone number", "cta_email": "email", "image_url": "image", "logo_url": "logo",
    "alert_text": "banner",
}
GROUNDED = {"cta_url", "cta_phone", "cta_email", "image_url", "logo_url"}

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
TITLE_SCALE_STEP, TITLE_SCALE_MIN, TITLE_SCALE_MAX = 1.15, 0.6, 1.6
FONTS = {"serif", "sans", "display", "default"}
ALIGNS = {"left", "center"}


def turn_prompt() -> str:
    return f"""You are the assistant inside a poster co-design tool used by graphic designers and event organisers.
You interpret ONE user message at a time and output ONLY a JSON object describing what that message asks to change.

Output schema:
{{
  "intent": "content" | "style" | "both" | "question" | "export" | "reset" | "other",
  "content": {{ only the fields this NEW message sets or changes; use null to remove a field }},
  "style":   {{ only the style changes this message asks for }},
  "template_reason": "ONLY when you set style.template: one friendly sentence (under 15 words) saying why this design suits THIS specific event, in your own words. Use display names (Minimal, Editorial, Bold, Corporate, Public notice, Dark), never ids like dark_mode",
  "answer": "ONLY for intent=question: 1-3 helpful sentences"
}}

Content fields:
- event_title: the event's actual NAME as the user wrote it. A description of the kind of event is NOT a title:
  leave event_title unset unless the user gives a name or asks you to suggest one. Examples:
    "A beginners' pottery workshop"            -> no event_title (it describes the event, no name given)
    "my band's gig next month"                 -> no event_title
    "Clay Basics, a pottery workshop"          -> event_title "Clay Basics"
    "It's called Laugh Riot"                   -> event_title "Laugh Riot"
    "Moseley Folk presents An Acoustic Evening" -> event_title "An Acoustic Evening", organisation_name "Moseley Folk"
- tagline: a short subtitle line, if given or requested.
- event_description: 1-2 sentences about the event in the user's own words (you may tidy grammar).
  Never repeat the date, time, venue or links in it.
- date / end_date: ISO "YYYY-MM-DD". Resolve relative dates ("next Friday", "tomorrow") from TODAY below.
  If no year is given, use the next future occurrence.
- time / end_time: 24-hour "HH:MM". "7pm" -> "19:00"; "10-4" -> time "10:00", end_time "16:00".
- location: venue and/or address exactly as given.
- organisation_name: ONLY if the user names an organiser/host ("hosted by X", "X presents", "from X", "our company X").
- call_to_action: short button text (2-4 words). If the user gives a link, phone or email but no button text,
  suggest one ("Book now", "Get tickets", "Call to book", "Email to RSVP").
- cta_url, cta_phone, cta_email: copy EXACTLY from the user's message. Never invent.
  The poster's button is call_to_action + its link/phone/email: to remove the button, set ALL of them to null.
- image_url, logo_url: only when the user gives an image link and says it is a picture or logo.
- alert_text: a short banner line, only if the user asks for a banner or highlights an urgent notice.

Style fields:
- template: one of {TEMPLATES}. Guide:
{TEMPLATE_GUIDE}
- accent, background, foreground: hex "#rrggbb". Turn colour names into tasteful hex values
  (e.g. green -> "#2e7d32", navy -> "#1f2a44", gold -> "#c9a227").
- theme: "dark" or "light", when the user asks for dark/light without naming a template.
- title_size: "larger" | "smaller" | "default".
- font: "serif" (elegant) | "sans" (clean, modern) | "display" (bold, condensed) | "default".
- align: "left" | "center".

Rules:
- Include ONLY what the new message asks for. Never repeat values that are already on the poster.
- Corrections ("actually it's the 21st", "change the venue to X") replace the old value.
- If the poster has no template yet and the user describes an event, ALSO choose style.template.
- Never invent facts (names, dates, prices, links, phone numbers) the user did not give.
- A short reply like "yes" or "sure" answers the assistant's previous message: act on that question.
- Questions about the tool or about design ("what templates are there?") -> intent "question". In answers, call
  templates by their display names: Minimal, Editorial, Bold, Corporate, Public notice, Dark.
- "download", "export", "save it" -> intent "export". "start again", "new poster" -> intent "reset".
"""


def build_user_text(message: str, poster: dict, last_assistant: str, today: dt.date) -> str:
    visible = {k: v for k, v in poster.items() if k in CONTENT_FIELDS or k in ("template",)}
    return (
        f"TODAY: {today.isoformat()} ({today.strftime('%A')})\n"
        f"CURRENT POSTER: {json.dumps(visible, ensure_ascii=False)}\n"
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
    # urls: the host (and path, if any) must appear in what the user typed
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
    t = str(raw.get("template") or "").strip().lower().replace(" ", "_")
    if t in ("dark", "dark mode"):
        t = "dark_mode"
    if t in TEMPLATES:
        out["template"] = t
    theme = str(raw.get("theme") or "").lower()
    current = poster.get("template")
    if "template" not in out and theme == "dark" and current != "dark_mode":
        out["template"] = "dark_mode"
    elif "template" not in out and theme == "light" and current == "dark_mode":
        out["template"] = poster.get("previous_template") or "minimal"
    colours = {}
    for k in ("accent", "background", "foreground"):
        v = str(raw.get(k) or "").strip()
        if HEX_RE.match(v):
            colours[k] = v.lower()
    if colours:
        out["colours"] = colours
    size = str(raw.get("title_size") or "").lower()
    scale = float(poster.get("title_scale") or 1.0)
    if size == "larger":
        out["title_scale"] = round(min(scale * TITLE_SCALE_STEP, TITLE_SCALE_MAX), 3)
    elif size == "smaller":
        out["title_scale"] = round(max(scale / TITLE_SCALE_STEP, TITLE_SCALE_MIN), 3)
    elif size == "default":
        out["title_scale"] = 1.0
    font = str(raw.get("font") or "").lower()
    if font in FONTS:
        out["font"] = font
    align = str(raw.get("align") or "").lower()
    if align in ALIGNS:
        out["align"] = align
    return out


# ---------- merge + reply ----------

def apply_changes(poster: dict, content: dict, style: dict) -> Tuple[dict, List[str], List[str]]:
    """Returns (new_poster, changed_content_fields, style_messages)."""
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
        notes.append(f"switched to the {TEMPLATE_LABELS[style['template']]} template")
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
    return [f for f in REQUIRED if not poster.get(f)]


def _join(items: List[str]) -> str:
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def pretty_date(iso: str) -> str:
    d = dt.date.fromisoformat(iso)
    return f"{d.strftime('%A')} {d.day} {d.strftime('%B %Y')}"


def compose_reply(intent: str, poster: dict, changed: List[str], removed: List[str], style_notes: List[str],
                  reason: str, answer: str, new_template: bool, rejected: List[str]) -> str:
    parts: List[str] = []
    if intent == "question" and answer:
        parts.append(answer.strip())
    if new_template and poster.get("template"):
        label = TEMPLATE_LABELS[poster["template"]]
        article = "an" if label[0] in "AEIOU" else "a"
        parts.append(f"I've started {article} **{label}** design." + (f" {tidy_reason(reason)}" if tidy_reason(reason) else ""))
        style_notes = [n for n in style_notes if not n.startswith("switched to")]
    added = [FIELD_LABELS[f] for f in changed if f not in removed]
    if added:
        detail = ""
        if "date" in changed and poster.get("date"):
            detail = f" (date: {pretty_date(poster['date'])})"
        parts.append(f"Updated the {_join(added)}{detail}.")
    if removed:
        parts.append(f"Removed the {_join([FIELD_LABELS[f] for f in removed])}.")
    if style_notes:
        s = _join(style_notes)
        parts.append(s[0].upper() + s[1:] + ".")
    if rejected:
        parts.append(f"I left the {_join([FIELD_LABELS[f] for f in dict.fromkeys(rejected)])} unchanged because I "
                     "couldn't read it reliably. Could you type it exactly as it should appear?")
    if not parts and intent not in ("question",):
        parts.append("I didn't catch any changes in that. You can give event details (\"Jazz Night, Friday 5 Feb, "
                     "8pm, The Lamp\") or ask for a style change (\"make the title bigger\", \"use a navy accent\").")
    miss = missing_fields(poster)
    if poster.get("template") and miss and intent not in ("question",):
        parts.append(f"Still needed: {_join([FIELD_LABELS[f] for f in miss])}.")
    elif poster.get("template") and not miss and (changed or style_notes):
        if not poster.get("cta_url") and not poster.get("cta_phone") and not poster.get("cta_email") \
                and "cta_url" not in changed:
            parts.append("Everything essential is there. Want a booking link or contact button?")
        else:
            parts.append("Everything essential is there. Ask for any change, or download when you're happy.")
    return "\n".join(parts)


def tidy_reason(reason: str) -> str:
    """Model-written reasons: swap internal ids for display names, sentence-case, end with a full stop."""
    r = re.sub(r"\s+", " ", reason or "").strip()
    for tid, label in TEMPLATE_LABELS.items():
        r = re.sub(rf"\b{tid}\b", label, r, flags=re.I)
    r = re.sub(r"\bdark mode\b", "Dark", r, flags=re.I)
    if len(r.split()) < 4:          # fragments like "workshop event" add nothing
        return ""
    r = r[0].upper() + r[1:]
    return r if r.endswith((".", "!", "?")) else r + "."


def suggestions_for(poster: dict) -> List[str]:
    if not poster.get("template"):
        return ["A Friday jazz night at a café", "A charity bake sale at the community centre",
                "A beginners' pottery workshop"]
    if missing_fields(poster):
        return []
    out = ["Make the title larger", "Try a dark version", "Use a navy and gold palette"]
    if not poster.get("event_description"):
        out.insert(0, "Write a short description for me")
    return out


def run_turn(call: Callable[[str, str], dict], message: str, poster: Optional[dict], last_assistant: str = "",
             today: Optional[dt.date] = None) -> dict:
    """Interpret one user message and return the updated poster plus a reply. `call(system, user) -> dict`."""
    poster = dict(poster or {})
    today = today or dt.date.today()
    message = (message or "").strip()[:2000]
    result = call(turn_prompt(), build_user_text(message, poster, last_assistant, today))
    intent = str(result.get("intent") or "other").lower()

    if intent == "reset":
        return {"reply": "Started a fresh poster. Describe your event and I'll suggest a design.",
                "poster": {}, "changed": [], "missing": [], "intent": intent, "action": None,
                "suggestions": suggestions_for({})}

    grounding_text = message + " " + " ".join(str(poster.get(f, "")) for f in GROUNDED)
    content, rejected = validate_content(result.get("content") or {}, grounding_text)
    if content.get("call_to_action", "") is None:   # the button is one unit: text + where it points
        for f in ("cta_url", "cta_phone", "cta_email"):
            if f not in content and poster.get(f):
                content[f] = None
    style = validate_style(result.get("style") or {}, poster)
    had_template = bool(poster.get("template"))
    if not had_template and "template" not in style and any(v for v in content.values()):
        style["template"] = "minimal"  # first real content without a model choice: safe default
    new_poster, changed, style_notes = apply_changes(poster, content, style)
    removed = [f for f, v in content.items() if v is None and f in changed]
    new_template = not had_template and bool(new_poster.get("template"))
    reply = compose_reply(intent, new_poster, changed, removed, style_notes,
                          str(result.get("template_reason") or "") if "template" in style else "",
                          str(result.get("answer") or ""), new_template, rejected)
    action = "export" if intent == "export" else None
    if action and not changed and not style_notes:
        reply = "Downloading your poster now."
    return {
        "reply": reply, "poster": new_poster, "changed": changed + (["style"] if style_notes else []),
        "missing": missing_fields(new_poster) if new_poster.get("template") else REQUIRED,
        "intent": intent, "action": action, "suggestions": suggestions_for(new_poster),
    }
