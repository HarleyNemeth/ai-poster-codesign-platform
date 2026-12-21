# main.py
# Ported from legacy/Backend/main.py (FYP submission). Behaviour is kept the same
# except for the deployment changes and "quick win" fixes listed in docs/LEGACY_AUDIT.md.
import base64
import ipaddress
import json
import logging
import os
import re
import socket
import time
import uuid
from pathlib import Path
from typing import Dict, List, Literal, Optional
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("poster")

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


# CORS
# The chat UI is now served from this app (same origin), so no origins are needed
# by default. ALLOWED_ORIGINS (comma-separated) can add more.

ALLOW_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]

app = FastAPI(title="AI Poster Co-Design")
if ALLOW_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOW_ORIGINS,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )


# LLM Setup
# Any OpenAI-compatible chat-completions provider. Default: Google Gemini free tier.
# (The FYP used GitHub Models, which GitHub retired on 30 July 2026.)

ENDPOINT = os.getenv("LLM_ENDPOINT", "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
MODEL_NAME = os.getenv("MODEL_NAME", "gemini-flash-lite-latest")
USE_JSON_MODE = os.getenv("JSON_MODE", "1") == "1"
REASONING_EFFORT = os.getenv("LLM_REASONING_EFFORT", "")  # e.g. "low"
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "20"))
# Comma-separated models tried in order when the previous one is out of quota (429), times out or is
# overloaded. Free-tier quotas are per model, so a chain multiplies the daily capacity.
FALLBACK_MODELS = [m.strip() for m in os.getenv("LLM_FALLBACK_MODELS", "").split(",") if m.strip()]
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def llm_api_key() -> str:
    return os.getenv("LLM_API_KEY", "")


class LLMError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


class OpenAICompatClient:
    """Minimal client for POST {endpoint}/chat/completions. Returns the reply text."""

    def __init__(self, endpoint: str, api_key: str):
        self.url = f"{endpoint}/chat/completions"
        self.http = httpx.Client(timeout=LLM_TIMEOUT, headers={"Authorization": f"Bearer {api_key}"})

    def complete(self, payload: dict) -> str:
        try:
            r = self.http.post(self.url, json=payload)
        except httpx.HTTPError as e:
            raise LLMError(504, f"LLM request failed: {e}") from e
        if r.status_code >= 400:
            raise LLMError(r.status_code, f"LLM HTTP {r.status_code}: {r.text[:300]}")
        try:
            content = r.json()["choices"][0]["message"].get("content")
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise LLMError(502, f"Unexpected LLM response ({r.headers.get('content-type')}): {r.text[:200]!r}") from e
        if not content:
            raise LLMError(502, "LLM returned an empty reply")
        return content


_llm = None


def get_llm():
    global _llm
    if _llm is None:
        key = llm_api_key()
        if not key:
            return None
        _llm = OpenAICompatClient(ENDPOINT, key)
    return _llm


# Constants

TEMPLATES = ["government", "modern", "minimal", "vibrant", "corporate", "dark_mode"]
DEFAULT_TEMPLATE = "modern"

TEMPLATE_GUIDE = """
- government: official public-sector notices and services (councils, NHS, GOV.UK style).
- modern: educational and professional events such as workshops, talks and courses.
- minimal: general community events and meetups where clarity matters most.
- vibrant: high-attention events: urgent notices, awareness campaigns, festivals, parties.
- corporate: formal organisational events: career fairs, recruitment, internships, networking.
- dark_mode: digital and tech events, online launches, gaming, night-time events.
"""


# Plan phase - Template inference

PLAN_PROMPT = f"""
You are an AI design planner. ONLY output JSON.

Allowed templates are EXACTLY:
{TEMPLATES}

When to use each template:
{TEMPLATE_GUIDE}

Given a free-text event description, return:

{{
 "template_suggestion": "<one of {TEMPLATES}>",
 "palette_suggestion": "govuk_default | govuk_high_contrast | brand_safe | dark_mode",
 "template_rationale": "Explain in ONE sentence why the chosen template fits.",
 "ask_government_guidelines": true,
 "needs_more_info": true or false
}}

Rules:
- ALWAYS return a template_suggestion.
- Choose the template that best matches the event context using the guide above.
- If unsure, choose "{DEFAULT_TEMPLATE}".
- If template_suggestion is "dark_mode", palette_suggestion MUST be "dark_mode".
- NEVER invent templates.
"""

# Collect phase — Data extraction

COLLECT_PROMPT = """
You are an AI field extractor. ONLY output JSON.

Extract structured event information from natural language or key:value text.
Preserve the user's original capitalisation and spelling for names, titles and places.

Required:
- event_title
- event_description
- date
- time
- location

Optional (include only if the user provided them):
- organisation_name
- call_to_action   (short button text, e.g. "Book your place")
- cta_url          (a web address)
- cta_phone        (a phone number)
- cta_email        (an email address)

Rules:
- Infer missing labels.
- Do NOT require repetition.
- Never invent values that the user did not give.

Always return every field you could extract.
If ANY required field is missing, ALSO include:
"follow_up": [list of ONLY the missing required field names]
"""


# Refine phase — layout operations (unchanged; refine is a known limitation)

REFINE_PROMPT = """
You are an AI layout-ops generator. ONLY output JSON.

Return layout_ops or an empty list.
"""


# Models

class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class GenerateRequest(BaseModel):
    conversation: List[ChatMessage] = Field(default_factory=list)
    prev_data: Optional[dict] = None
    mode: Optional[str] = "plan"


# Utilities

def parse_json_strict(text: str) -> dict:
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        m = re.search(r"\{.*\}", text or "", flags=re.DOTALL)
        if not m:
            raise ValueError("Model returned non-JSON")
        data = json.loads(m.group(0))
    # Some models wrap the object in a list: [{...}]
    if isinstance(data, list) and data and isinstance(data[0], dict):
        data = data[0]
    if not isinstance(data, dict):
        raise ValueError("Model returned JSON that is not an object")
    return data


def merge_user_messages(conv):
    return "\n".join(m.content.strip() for m in conv if m.role == "user" and m.content.strip())


def normalize_text(s):
    if not s:
        return ""
    s = re.sub(r"\s*,\s*,+", ", ", s)
    return s.strip()


def call_llm(client, system_prompt: str, user_text: str, max_tokens: int):
    payload = {
        "model": MODEL_NAME,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text},
        ],
        "temperature": 0,
        "max_tokens": max_tokens,
    }
    if USE_JSON_MODE:
        payload["response_format"] = {"type": "json_object"}
    if REASONING_EFFORT:
        payload["reasoning_effort"] = REASONING_EFFORT
    models = [MODEL_NAME] + [m for m in FALLBACK_MODELS if m != MODEL_NAME]
    last_error = None
    for model in models:
        try:
            return parse_json_strict(client.complete({**payload, "model": model}))
        except LLMError as e:
            if e.status_code not in RETRYABLE_STATUS:
                raise
            last_error = e
            log.warning("Model %s failed (%s %s); trying next model", model, e.status_code, str(e)[:120])
    raise last_error


# Health check (replaces the /test and /coach endpoints the Wix code called)

@app.get("/health")
def health():
    return {"status": "ok", "llm_configured": bool(llm_api_key()), "model": MODEL_NAME}


# /generate — main endpoint

@app.post("/generate")
def generate(req: GenerateRequest):
    if not llm_api_key():
        raise HTTPException(503, "LLM not configured")

    client = get_llm()
    if client is None:
        raise HTTPException(503, "LLM unavailable")

    mode = (req.mode or "plan").lower()
    # Keep the user's original casing for the LLM (titles, names, places).
    user_text = normalize_text(merge_user_messages(req.conversation))

    prev_template = None
    government_choice = None
    if req.prev_data:
        prev_template = req.prev_data.get("template")
        government_choice = req.prev_data.get("government_style")

    # Government override: explicit opt-in recorded by the UI's gov-check step
    if mode == "plan" and government_choice is True:
        return {
            "template_suggestion": "government",
            "palette_suggestion": "govuk_default",
            "template_rationale": "User opted to follow government design standards.",
            "ask_government_guidelines": False,
            "needs_more_info": False,
        }

    try:
        if mode == "plan":
            result = call_llm(client, PLAN_PROMPT, user_text or "event poster", 1500)
            if result.get("template_suggestion") not in TEMPLATES:
                result["template_suggestion"] = prev_template or DEFAULT_TEMPLATE
            if result["template_suggestion"] == "dark_mode":
                result["palette_suggestion"] = "dark_mode"
            # Always ask the government question once
            result["ask_government_guidelines"] = True
            return result

        # COLLECT / REFINE — persist template
        sys_prompt = COLLECT_PROMPT if mode == "collect" else REFINE_PROMPT
        result = call_llm(client, sys_prompt, user_text, 1500)
    except LLMError as e:
        if e.status_code == 429:
            log.warning("LLM rate limited: %s", e)
            return JSONResponse(
                status_code=429,
                content={"error": "rate_limited", "detail": "The free AI quota is busy. Please wait a minute and try again."},
            )
        log.error("LLM request failed: %s", e)
        raise HTTPException(502, "LLM request failed")
    except ValueError:
        log.exception("LLM returned invalid JSON")
        raise HTTPException(502, "LLM returned invalid JSON")

    if prev_template and "template_suggestion" not in result:
        result["template_suggestion"] = prev_template

    return result


# Static files + pages

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/poster.html")
def poster_html():
    return FileResponse(STATIC_DIR / "poster.html")


# Img proxy (lets html2canvas capture external images without CORS taint)

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 3


def is_public_http_url(url: str) -> bool:
    """True only for http(s) URLs whose host resolves exclusively to public IPs (SSRF guard)."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except (socket.gaierror, UnicodeError):
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return False
    return True


@app.get("/img-proxy")
async def img_proxy(url: str):
    if not is_public_http_url(url):
        raise HTTPException(400, "Invalid URL")
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as http:
            current = url
            for _ in range(MAX_REDIRECTS + 1):
                r = await http.get(current)
                if r.is_redirect:
                    nxt = str(r.next_request.url) if r.next_request else ""
                    if not is_public_http_url(nxt):
                        raise HTTPException(400, "Redirect to disallowed URL")
                    current = nxt
                    continue
                break
            else:
                raise HTTPException(502, "Too many redirects")
            r.raise_for_status()
        ctype = r.headers.get("content-type", "")
        if not ctype.startswith("image/"):
            raise HTTPException(415, "URL is not an image")
        if len(r.content) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "Image too large")
        return Response(content=r.content, media_type=ctype)
    except HTTPException:
        raise
    except httpx.HTTPError as e:
        log.warning("Image proxy failed for %s: %s", url, e)
        raise HTTPException(502, "Proxy error")


# Storing PNG + PNG download (kept for API compatibility; the new UI downloads in-browser)

PNG_STORE: Dict[str, Dict[str, object]] = {}
PNG_TTL = 600


def cleanup_png():
    now = time.time()
    for k, v in list(PNG_STORE.items()):
        if now - v["ts"] > PNG_TTL:
            PNG_STORE.pop(k, None)


@app.post("/store-png")
async def store_png(payload: dict, request: Request):
    cleanup_png()
    data_url = payload.get("data_url", "")
    m = re.match(r"^data:image/(png|jpeg);base64,(.+)$", data_url, flags=re.I)
    if not m:
        raise HTTPException(400, "Invalid data URL")
    try:
        data = base64.b64decode(m.group(2), validate=True)
    except ValueError:
        raise HTTPException(400, "Invalid base64 data")

    fid = str(uuid.uuid4())
    PNG_STORE[fid] = {"bytes": data, "ts": time.time()}
    return {"download_url": str(request.url_for("download_png", fid=fid))}


@app.get("/dl/{fid}", name="download_png")
def download_png(fid: str):
    item = PNG_STORE.pop(fid, None)
    if not item:
        raise HTTPException(404, "Not found or expired")
    return Response(
        content=item["bytes"],
        media_type="image/png",
        headers={"Content-Disposition": 'attachment; filename="poster.png"'},
    )
