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
