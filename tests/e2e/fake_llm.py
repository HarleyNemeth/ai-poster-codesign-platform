"""Deterministic OpenAI-compatible stub so the UI pipeline can be tested without a real model."""
import json
import re

from fastapi import FastAPI, Request

app = FastAPI()


def reply(obj):
    return {"choices": [{"message": {"role": "assistant", "content": json.dumps(obj)}}]}


@app.post("/v1/chat/completions")
async def chat(req: Request):
    body = await req.json()
    system = body["messages"][0]["content"]
    user = body["messages"][1]["content"]
    low = user.lower()

    if "co-design tool for posters" in system:
        return reply(turn(user))
    if "text read (by OCR)" in system:
        return reply(import_roles(user))

    if "design planner" in system:
        t = "modern"
        if "gaming" in low or "online" in low:
            t = "dark_mode"
        elif "council" in low:
            t = "government"
        elif "festival" in low:
            t = "vibrant"
        return reply({"template_suggestion": t, "palette_suggestion": "brand_safe",
                      "template_rationale": f"Stub chose {t}.", "ask_government_guidelines": True,
                      "needs_more_info": True})

    if "field extractor" in system:
        out = {}
        keys = {"title": "event_title", "description": "event_description", "date": "date", "time": "time",
                "location": "location", "organisation": "organisation_name", "cta": "call_to_action",
                "url": "cta_url", "phone": "cta_phone", "email": "cta_email"}
        for line in re.split(r"[\n;]", user):
            m = re.match(r"\s*(\w+)\s*:\s*(.+)", line)
            if m and m.group(1).lower() in keys:
                out[keys[m.group(1).lower()]] = m.group(2).strip()
        missing = [f for f in ["event_title", "event_description", "date", "time", "location"] if f not in out]
        if missing:
            out["follow_up"] = missing
        return reply(out)

    # refine
    return reply({"layout_ops": [{"op": "resize", "target": "title", "value": "larger"}]})


MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]


def import_roles(user):
    """Stub labeller for OCR blocks: biggest text is the title, dates/addresses/links by pattern."""
    blocks = []
    for line in user.splitlines():
        m = re.match(r"\[(\d+)\] x=\S+ y=(\S+) w=\S+ h=\S+ size=(\S+): (.*)", line)
        if m:
            blocks.append((int(m.group(1)), float(m.group(2)), float(m.group(3)), m.group(4)))
    roles, content = [], {}
    if not blocks:
        return {"kind": "poster", "roles": [], "content": {}}
    title_i = max(blocks, key=lambda b: b[2])[0]
    for i, y, size, text in blocks:
        low = text.lower()
        if i == title_i:
            role = "title"; content["event_title"] = text
        elif re.search(r"\d{1,2} (" + "|".join(MONTHS) + r") \d{4}", low):
            role = "when"
            d = re.search(r"(\d{1,2}) (" + "|".join(MONTHS) + r") (\d{4})", low)
            content["date"] = f"{d.group(3)}-{MONTHS.index(d.group(2)) + 1:02d}-{int(d.group(1)):02d}"
            t = re.search(r"(\d{1,2})(?:[.:](\d{2}))?\s*pm", low)
            if t:
                content["time"] = f"{int(t.group(1)) + 12:02d}:{t.group(2) or '00'}"
        elif re.search(r"\b(street|road|st|lane)\b", low):
            role = "venue"; content["location"] = text
        elif re.search(r"\w+\.(com|org|co\.uk)", low):
            role = "cta"; content["call_to_action"] = "Book"; content["cta_url"] = re.search(r"[\w.-]+\.(com|org|co\.uk)\S*", low).group(0)
        elif y < 0.12 and text.isupper():
            role = "org"; content["organisation_name"] = text.title()
        else:
            role = "other"
        roles.append({"i": i, "role": role})
    return {"kind": "poster", "roles": roles, "content": content}


def turn(user):
    """Stub of the /chat turn protocol (app/assistant.py): 'key: value; ...' details + keyword styles."""
    msg = user.split("USER'S NEW MESSAGE:", 1)[1].strip()
    has_template = '"template"' in user.split("ASSISTANT'S PREVIOUS MESSAGE:")[0]
    low = msg.lower()
    out = {"intent": "other", "content": {}, "style": {}}
    keys = {"title": "event_title", "description": "event_description", "date": "date", "time": "time",
            "location": "location", "venue": "location", "organiser": "organisation_name", "cta": "call_to_action",
            "url": "cta_url", "phone": "cta_phone", "email": "cta_email", "tagline": "tagline"}
    for part in re.split(r"[\n;]", msg):
        m = re.match(r"\s*(\w+)\s*:\s*(.+)", part)
        if m and m.group(1).lower() in keys:
            out["content"][keys[m.group(1).lower()]] = m.group(2).strip()
    if "remove the button" in low:
        out["content"].update(call_to_action=None, cta_url=None)
    style = out["style"]
    if "dark" in low:
        style["template"] = "dark_mode"
    if "public notice" in low or "council" in low:
        style["template"] = "government"
    if "bigger title" in low or "title bigger" in low or "title larger" in low:
        style["title_size"] = "larger"
    if "navy background" in low:
        style["background"] = "#1f2a44"
        style["foreground"] = "#ffffff"
    if not has_template and not style.get("template") and len(msg) > 12 and "?" not in msg:
        style["template"] = "vibrant" if "festival" in low else "modern"
        out["template_reason"] = "This stub picked a design for testing purposes."
    pending = "PENDING UPLOAD: yes" in user
    if pending and ("rebuild" in low or "editable" in low):
        return {"intent": "import", "import": "rebuild"}
    if pending and "background" in low:
        return {"intent": "import", "import": "background"}
    if pending and ("picture" in low or "logo" in low):
        return {"intent": "import", "import": "logo" if "logo" in low else "image"}
    if low.startswith("undo"):
        return {"intent": "undo"}
    if low.startswith("redo"):
        return {"intent": "redo"}
    if "what can you do" in low:
        return {"intent": "help"}
    els = []
    if "title to the top" in low:
        els.append({"target": "title", "place": "top"})
    if "centre the title" in low or "center the title" in low:
        els.append({"target": "title", "align": "center"})
    if "make this bigger" in low:
        els.append({"target": "selected", "size": "larger"})
    if "make this red" in low:
        els.append({"target": "selected", "colour": "#c0392b"})
    if "lock the title" in low:
        els.append({"target": "title", "locked": True})
    if els:
        out["elements"] = els
    adds = []
    if "free entry badge" in low:
        adds.append({"type": "badge", "text": "FREE ENTRY", "rotate": 10})
    if "qr code" in low:
        adds.append({"type": "qr"})
    if adds:
        out["add"] = adds
    m = re.search(r"palette: ?([a-z-]+)", low)
    if m:
        style["palette"] = m.group(1)
    if "gradient" in low:
        out["background"] = {"gradient": ["#ff7a3d", "#c2185b"], "angle": 160}
    if low.startswith("menu"):
        # "Menu: Starters = Soup 6.50, Bread 3; Mains = Hake 21"
        ops = []
        for sec in msg.split(":", 1)[1].split(";"):
            if "=" not in sec:
                continue
            name, items = sec.split("=", 1)
            parsed = []
            for it in items.split(","):
                mm = re.match(r"\s*(.+?)\s+(\d+(?:\.\d+)?)\s*$", it)
                if mm:
                    parsed.append({"name": mm.group(1), "price": mm.group(2)})
            ops.append({"op": "add_section", "section": name.strip(), "items": parsed})
        out["menu"] = ops
        style["kind"] = "menu"
        style.pop("template", None)
        out.pop("template_reason", None)
    if "?" in msg:
        out["intent"] = "question"
        out["answer"] = "There are six designs: Minimal, Editorial, Bold, Corporate, Public notice and Dark."
    elif "download" in low:
        out["intent"] = "export"
    elif out["content"] or style or out.get("elements") or out.get("add") or out.get("menu") or out.get("background"):
        out["intent"] = "both"
    return out
