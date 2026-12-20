# main.py
import os, json, re, base64, time, uuid
from typing import List, Literal, Optional, Dict

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from azure.ai.inference import ChatCompletionsClient
from azure.core.credentials import AzureKeyCredential

from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, Response
import httpx


# CORS

WIX_ORIGIN = os.getenv("WIX_ORIGIN","https://harleynemeth17.wixsite.com")
AZURE_ORIGIN = os.getenv(
    "AZURE_ORIGIN",
    "https://fypapi-hqc4excseffffbez.germanywestcentral-01.azurewebsites.net"
)
ALLOW_ORIGINS = [WIX_ORIGIN, AZURE_ORIGIN]

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOW_ORIGINS,
    allow_methods=["GET","POST","OPTIONS"],
    allow_headers=["*"],
    allow_credentials=True,
)


# LLM Setup

ENDPOINT = "https://models.inference.ai.azure.com"
MODEL_NAME = os.getenv("MODEL_NAME","gpt-4o-mini")
USE_JSON_MODE = os.getenv("JSON_MODE","1") == "1"
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN","")

_llm = None
def get_llm():
    global _llm
    if _llm is None:
        if not GITHUB_TOKEN:
            return None
        _llm = ChatCompletionsClient(
            endpoint=ENDPOINT,
            credential=AzureKeyCredential(GITHUB_TOKEN)
        )
    return _llm


# Constants

TEMPLATES = ["government","modern","minimal","vibrant","corporate"]
DEFAULT_TEMPLATE = "modern"


# Plan phase - Template inference

PLAN_PROMPT = f"""
You are an AI design planner. ONLY output JSON.

Allowed templates are EXACTLY:
{TEMPLATES}

Given a free‑text event description, return:

{{
 "template_suggestion": "<one of {TEMPLATES}>",
 "palette_suggestion": "govuk_default | govuk_high_contrast | brand_safe",
 "template_rationale": "Explain in ONE sentence why the chosen template fits.",
 "ask_government_guidelines": true,
 "needs_more_info": true or false
}}

Rules:
- ALWAYS return a template_suggestion.
- If unsure, choose "{DEFAULT_TEMPLATE}".
- NEVER invent templates.
"""

# Collect phase — Data extraction

COLLECT_PROMPT = """
You are an AI field extractor. ONLY output JSON.

Extract structured event information from natural language or key:value text.

Required:
- event_title
- event_description
- date
- time
- location

Rules:
- Infer missing labels.
- Do NOT require repetition.

If ANY required field is missing:
{"follow_up":["event_title","event_description","date","time","location"]}

Else:
Return all extracted fields.
"""


# Refine phase — layout operations

REFINE_PROMPT = """
You are an AI layout‑ops generator. ONLY output JSON.

Return layout_ops or an empty list.
"""


# Models

class ChatMessage(BaseModel):
    role: Literal["system","user","assistant"]
    content: str

class GenerateRequest(BaseModel):
    conversation: List[ChatMessage] = Field(default_factory=list)
    prev_data: Optional[dict] = None
    mode: Optional[str] = "plan"


# Utilities

def parse_json_strict(text:str):
    try:
        return json.loads(text)
    except:
        m = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not m:
            raise ValueError("Model returned non‑JSON")
        return json.loads(m.group(0))

def merge_user_messages(conv):
    return "\n".join(
        m.content.strip()
        for m in conv
        if m.role=="user" and m.content.strip()
    )

def normalize_text(s):
    if not s: return ""
    s = re.sub(r"\s*,\s*,+", ", ", s)
    return s.strip()


# /generate — main endpoint

@app.post("/generate")
def generate(req:GenerateRequest):

    if not GITHUB_TOKEN:
        raise HTTPException(503,"LLM not configured")

    client = get_llm()
    if client is None:
        raise HTTPException(503,"LLM unavailable")

    mode = (req.mode or "plan").lower()
    user_text = normalize_text(merge_user_messages(req.conversation)).lower()

    prev_template = None
    government_choice = None
    if req.prev_data:
        prev_template = req.prev_data.get("template")
        government_choice = req.prev_data.get("government_style")

    # Government override
    if government_choice is True:
        return {
            "template_suggestion": "government",
            "palette_suggestion": "govuk_default",
            "template_rationale": "User opted to follow government design standards.",
            "ask_government_guidelines": False,
            "needs_more_info": False
        }


    # PLAN mode — always ask and always apply template

    if mode == "plan":

        # User explicitly agrees to government standards
        if any(w in user_text for w in ["yes","agree","follow","government","gov"]):
            return {
                "template_suggestion": "government",
                "palette_suggestion": "govuk_default",
                "template_rationale": "User agreed to follow government design standards.",
                "ask_government_guidelines": False,
                "needs_more_info": False
            }

        # User explicitly declines
        if any(w in user_text for w in ["no","don't","do not","not government"]):
            pass  # fall through to normal inference

        sys_prompt = PLAN_PROMPT
        messages = [
            {"role":"system","content":sys_prompt},
            {"role":"user","content": user_text or "event poster"}
        ]

        payload = {
            "model": MODEL_NAME,
            "messages": messages,
            "temperature": 0,
            "max_tokens": 500
        }
        if USE_JSON_MODE:
            payload["response_format"] = {"type":"json_object"}

        resp = client.complete(payload)
        result = parse_json_strict(resp.choices[0].message.content)

        # Enforce template existence
        if not result.get("template_suggestion"):
            result["template_suggestion"] = prev_template or DEFAULT_TEMPLATE

        # Always ask government question once
        result["ask_government_guidelines"] = True
        return result

    # COLLECT / REFINE — persist template
    sys_prompt = COLLECT_PROMPT if mode=="collect" else REFINE_PROMPT
    messages = [
        {"role":"system","content":sys_prompt},
        {"role":"user","content": user_text}
    ]

    payload = {
        "model": MODEL_NAME,
        "messages": messages,
        "temperature": 0,
        "max_tokens": 700
    }
    if USE_JSON_MODE:
        payload["response_format"] = {"type":"json_object"}

    resp = client.complete(payload)
    result = parse_json_strict(resp.choices[0].message.content)

    # Persist template across phases
    if prev_template and "template_suggestion" not in result:
        result["template_suggestion"] = prev_template

    return result


# Static files

app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/poster.html")
def poster_html():
    return FileResponse("static/poster.html")


# Img proxy

SAFE_URL_RE = re.compile(r"^https?://", re.IGNORECASE)

@app.get("/img-proxy")
async def img_proxy(url:str):
    if not SAFE_URL_RE.match(url):
        raise HTTPException(400,"Invalid URL")
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            r = await http.get(url)
            r.raise_for_status()
        return Response(
            content=r.content,
            media_type=r.headers.get("content-type","application/octet-stream")
        )
    except:
        raise HTTPException(502,"Proxy error")


# storing PNG + PNG download

PNG_STORE: Dict[str, Dict[str,object]] = {}
PNG_TTL = 600

def cleanup_png():
    now = time.time()
    for k, v in list(PNG_STORE.items()):
        if now - v["ts"] > PNG_TTL:
            PNG_STORE.pop(k, None)

@app.post("/store-png")
async def store_png(payload:dict):
    cleanup_png()
    data_url = payload.get("data_url","")
    m = re.match(r"^data:image/(png|jpeg);base64,(.+)$", data_url, flags=re.I)
    if not m:
        raise HTTPException(400,"Invalid data URL")

    fid = str(uuid.uuid4())
    PNG_STORE[fid] = {
        "bytes": base64.b64decode(m.group(2)),
        "ts": time.time()
    }
    return {"download_url": f"{AZURE_ORIGIN}/dl/{fid}"}

@app.get("/dl/{fid}")
def download_png(fid:str):
    item = PNG_STORE.pop(fid, None)
    if not item:
        raise HTTPException(404,"Not found or expired")
    return Response(
        content=item["bytes"],
        media_type="image/png",
        headers={"Content-Disposition": 'attachment; filename="poster.png"'}
    )