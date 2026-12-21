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

    if "poster co-design tool" in system:
        return reply(turn(user))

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
    if "?" in msg:
        out["intent"] = "question"
        out["answer"] = "There are six designs: Minimal, Editorial, Bold, Corporate, Public notice and Dark."
    elif "download" in low:
        out["intent"] = "export"
    elif out["content"] or style:
        out["intent"] = "both"
    return out
