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
import threading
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

import assistant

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
    """Client for the generic LLM_* provider (kept as the test seam)."""
    global _llm
    if _llm is None:
        key = llm_api_key()
        if not key:
            return None
        _llm = OpenAICompatClient(ENDPOINT, key)
    return _llm


# Provider router
# Free tiers are volatile: GitHub Models was retired, and Gemini allows ~20 requests/day on some models.
# So several OpenAI-compatible providers are chained, open-weight models first. A provider is used only
# when its key is set. Models can be overridden per provider with <NAME>_MODELS.

PROVIDER_PRESETS: Dict[str, dict] = {
    # Open-weight models (Apache-2.0) on free hosted inference
    "groq": {"endpoint": "https://api.groq.com/openai/v1",
             "models": "openai/gpt-oss-20b,qwen/qwen3.8-27b,openai/gpt-oss-120b", "json_mode": True},
    "cloudflare": {"endpoint": "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1",
                   "models": "@cf/openai/gpt-oss-20b,@cf/qwen/qwen3-30b-a3b-fp8", "json_mode": False},
    "openrouter": {"endpoint": "https://openrouter.ai/api/v1",
                   "models": "openai/gpt-oss-20b:free,qwen/qwen3-coder:free", "json_mode": True},
    # Self-hosted open weights (no key; enabled by OLLAMA_BASE_URL)
    "ollama": {"endpoint": "", "models": "qwen3:8b", "json_mode": True, "keyless": True},
    # Proprietary fallback
    "gemini": {"endpoint": "https://generativelanguage.googleapis.com/v1beta/openai",
               "models": "gemini-flash-lite-latest,gemini-flash-latest", "json_mode": True,
               "reasoning_effort": "low"},
}
DEFAULT_PROVIDER_ORDER = "groq,cloudflare,openrouter,ollama,gemini,custom"
COOLDOWN_SECONDS = float(os.getenv("LLM_COOLDOWN_SECONDS", "60"))


class Provider(BaseModel):
    model_config = {"arbitrary_types_allowed": True}
    name: str
    client: object
    models: List[str]
    json_mode: bool = True
    reasoning_effort: str = ""


_preset_clients: Dict[str, OpenAICompatClient] = {}
_cooldown_until: Dict[tuple, float] = {}


def reset_cooldowns():
    _cooldown_until.clear()


def _split(s: str) -> List[str]:
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def _preset_provider(name: str) -> Optional[Provider]:
    preset = PROVIDER_PRESETS[name]
    env = name.upper()
    key = os.getenv(f"{env}_API_KEY", "")
    endpoint = preset["endpoint"]
    if name == "ollama":
        endpoint = os.getenv("OLLAMA_BASE_URL", "").rstrip("/")
        if not endpoint:
            return None
        endpoint = endpoint if endpoint.endswith("/v1") else endpoint + "/v1"
        key = key or "ollama"
    elif name == "cloudflare":
        account = os.getenv("CLOUDFLARE_ACCOUNT_ID", "")
        if not account:
            return None
        endpoint = endpoint.format(account_id=account)
    if not key:
        return None
    if name not in _preset_clients:
        _preset_clients[name] = OpenAICompatClient(endpoint, key)
    return Provider(
        name=name,
        client=_preset_clients[name],
        models=_split(os.getenv(f"{env}_MODELS", "")) or _split(preset["models"]),
        json_mode=preset.get("json_mode", True),
        reasoning_effort=preset.get("reasoning_effort", ""),
    )


def get_providers() -> List[Provider]:
    """Configured providers in priority order (LLM_PROVIDER_ORDER)."""
    providers: List[Provider] = []
    for name in _split(os.getenv("LLM_PROVIDER_ORDER", DEFAULT_PROVIDER_ORDER)):
        if name == "custom":
            if llm_api_key():
                client = get_llm()
                if client is not None:
                    models = [MODEL_NAME] + [m for m in FALLBACK_MODELS if m != MODEL_NAME]
                    providers.append(Provider(name="custom", client=client, models=models,
                                              json_mode=USE_JSON_MODE, reasoning_effort=REASONING_EFFORT))
        elif name in PROVIDER_PRESETS:
            p = _preset_provider(name)
            if p:
                providers.append(p)
    return providers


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


# Output budget for a /chat turn. Groq counts max_tokens against its tokens-per-minute limit, so keep it lean:
# a turn's JSON is usually < 300 tokens; a large menu in one message fits in ~1200.
CHAT_MAX_TOKENS = int(os.getenv("CHAT_MAX_TOKENS") or "1400")


def call_llm(providers: List[Provider], system_prompt: str, user_text: str, max_tokens: int):
    """Try each provider/model in order. Falls through on quota (429), overload or timeout.
    A model that returned 429 is skipped for COOLDOWN_SECONDS so later requests fail over fast."""
    base = {
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text},
        ],
        "temperature": 0,
        "max_tokens": max_tokens,
    }
    last_error = None
    now = time.time()
    for p in providers:
        payload = dict(base)
        if p.json_mode:
            payload["response_format"] = {"type": "json_object"}
        if p.reasoning_effort:
            payload["reasoning_effort"] = p.reasoning_effort
        for model in p.models:
            if _cooldown_until.get((p.name, model), 0) > now:
                continue
            try:
                return parse_json_strict(p.client.complete({**payload, "model": model}))
            except ValueError as e:
                # The model answered, but not with a JSON object: another model may do better.
                last_error = LLMError(502, f"{p.name}/{model} returned invalid JSON: {e}")
                log.warning("%s", last_error)
                continue
            except LLMError as e:
                last_error = e
                msg = str(e)
                log.warning("%s/%s failed (%s %s)", p.name, model, e.status_code, msg[:200])
                if e.status_code == 429:
                    _cooldown_until[(p.name, model)] = time.time() + COOLDOWN_SECONDS
                elif e.status_code == 404:  # model retired or not available on this key: stop asking for an hour
                    _cooldown_until[(p.name, model)] = time.time() + 3600
                elif e.status_code in (401, 403):  # bad or revoked key: bench every model of this provider
                    for m in p.models:
                        _cooldown_until[(p.name, m)] = time.time() + 3600
                if (e.status_code in RETRYABLE_STATUS or e.status_code == 404
                        or (e.status_code in (400, 422) and "json" in msg.lower())):
                    continue  # model-specific: overloaded, quota, unknown model, or failed JSON mode
                break  # provider-level (bad key, unsupported parameter): skip to the next provider
    raise last_error or LLMError(429, "All models are cooling down after hitting their quota")


# Abuse protection: per-client and global request budgets for /generate (in memory, per instance).
# The global daily cap protects the shared free AI quota even if per-client limits are evaded.

RATE_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "15"))
RATE_PER_DAY = int(os.getenv("RATE_LIMIT_PER_DAY", "150"))
GLOBAL_PER_DAY = int(os.getenv("GLOBAL_LIMIT_PER_DAY", "2000"))
_hits: Dict[str, List[float]] = {}
_global = {"day": "", "count": 0}


def reset_rate_limits():
    _hits.clear()
    _global.update(day="", count=0)
    _print_hits.clear()


def client_id(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def check_rate_limit(request: Request) -> Optional[str]:
    now = time.time()
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    if _global["day"] != today:
        _global.update(day=today, count=0)
    if _global["count"] >= GLOBAL_PER_DAY:
        return "The service has reached today's free AI limit. Please try again tomorrow."
    cid = client_id(request)
    hits = [t for t in _hits.get(cid, []) if now - t < 86400]
    if len(hits) >= RATE_PER_DAY:
        _hits[cid] = hits
        return "You've reached today's request limit. Please try again tomorrow."
    if sum(1 for t in hits if now - t < 60) >= RATE_PER_MINUTE:
        _hits[cid] = hits
        return "Too many requests. Please wait a minute and try again."
    hits.append(now)
    _hits[cid] = hits
    if len(_hits) > 10000:  # bound memory
        for k in list(_hits)[:5000]:
            _hits.pop(k, None)
    _global["count"] += 1
    return None


# Health check (replaces the /test and /coach endpoints the Wix code called)

@app.get("/health")
def health():
    providers = get_providers()
    return {
        "status": "ok",
        "version": (os.getenv("RENDER_GIT_COMMIT") or "dev")[:7],  # set by Render: confirms which build is live
        "llm_configured": bool(providers),
        "model": providers[0].models[0] if providers else None,
        "providers": [{"name": p.name, "models": p.models} for p in providers],
    }


# /generate — main endpoint

@app.post("/generate")
def generate(req: GenerateRequest, request: Request):
    providers = get_providers()
    if not providers:
        raise HTTPException(503, "LLM not configured")

    limited = check_rate_limit(request)
    if limited:
        return JSONResponse(status_code=429, content={"error": "rate_limited", "detail": limited})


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
            result = call_llm(providers, PLAN_PROMPT, user_text or "event poster", 1500)
            if result.get("template_suggestion") not in TEMPLATES:
                result["template_suggestion"] = prev_template or DEFAULT_TEMPLATE
            if result["template_suggestion"] == "dark_mode":
                result["palette_suggestion"] = "dark_mode"
            # Always ask the government question once
            result["ask_government_guidelines"] = True
            return result

        # COLLECT / REFINE — persist template
        sys_prompt = COLLECT_PROMPT if mode == "collect" else REFINE_PROMPT
        result = call_llm(providers, sys_prompt, user_text, 1500)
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


# /chat: the conversation engine (assistant.py). One LLM call per user turn; the server
# validates, grounds and merges the change set and writes the reply. /generate above is kept
# for API compatibility with the FYP (Appendix B tests).

class ChatRequest(BaseModel):
    message: str = Field(max_length=2000)
    poster: Optional[dict] = None
    last_assistant: Optional[str] = Field(default="", max_length=4000)
    selected: Optional[str] = Field(default=None, max_length=40)
    pending_import: bool = False
    turn: int = Field(default=0, ge=0, le=100000)


MAX_DOC_CHARS = 60000   # the design document without image data (images stay in the browser)


def london_today():
    try:
        from zoneinfo import ZoneInfo
        return __import__("datetime").datetime.now(ZoneInfo("Europe/London")).date()
    except Exception:  # no tz database available
        return __import__("datetime").date.today()


@app.post("/chat")
def chat(req: ChatRequest, request: Request):
    providers = get_providers()
    if not providers:
        raise HTTPException(503, "LLM not configured")
    if req.poster and len(json.dumps(req.poster)) > MAX_DOC_CHARS:
        raise HTTPException(413, "Poster state too large")
    limited = check_rate_limit(request)
    if limited:
        return JSONResponse(status_code=429, content={"error": "rate_limited", "detail": limited})
    try:
        return assistant.run_turn(lambda system, user: call_llm(providers, system, user, CHAT_MAX_TOKENS),
                                  req.message, req.poster, req.last_assistant or "", london_today(),
                                  selected=req.selected, pending_import=req.pending_import, turn=req.turn)
    except LLMError as e:
        if e.status_code == 429:
            return JSONResponse(status_code=429, content={
                "error": "rate_limited", "detail": "The free AI quota is busy. Please wait a minute and try again."})
        log.error("LLM request failed: %s", e)
        raise HTTPException(502, "LLM request failed")
    except ValueError:
        log.exception("LLM returned invalid JSON")
        raise HTTPException(502, "LLM returned invalid JSON")


# /import/analyse: text blocks read from an uploaded image (OCR runs in the browser) -> an editable design.
# The image itself never leaves the browser; only the text, its positions and sampled colours are sent.

class ImportBlock(BaseModel):
    text: str = Field(max_length=400)
    x: float = 0
    y: float = 0
    w: float = 0
    h: float = 0
    size: float = 0
    colour: Optional[str] = Field(default=None, max_length=7)
    plate: Optional[str] = Field(default=None, max_length=7)
    align: Optional[str] = Field(default=None, max_length=6)
    rotate: float = Field(default=0, ge=-60, le=60)
    shape: Optional[str] = Field(default=None, max_length=8)       # plate shape: circle | rounded | rect
    conf: float = Field(default=100, ge=0, le=100)                  # OCR confidence


class ImportRequest(BaseModel):
    blocks: List[ImportBlock] = Field(default_factory=list, max_length=80)
    note: Optional[str] = Field(default="", max_length=300)
    background: Optional[dict] = None
    objects: Optional[List[dict]] = Field(default=None, max_length=24)
    colours: Optional[Dict[str, str]] = None


@app.post("/import/analyse")
def import_analyse(req: ImportRequest, request: Request):
    providers = get_providers()
    if not providers:
        raise HTTPException(503, "LLM not configured")
    limited = check_rate_limit(request)
    if limited:
        return JSONResponse(status_code=429, content={"error": "rate_limited", "detail": limited})
    try:
        return assistant.run_import(lambda system, user: call_llm(providers, system, user, 2500),
                                    [b.model_dump() for b in req.blocks], london_today(), req.note or "",
                                    req.background, req.objects, req.colours)
    except LLMError as e:
        if e.status_code == 429:
            return JSONResponse(status_code=429, content={
                "error": "rate_limited", "detail": "The free AI quota is busy. Please wait a minute and try again."})
        log.error("LLM request failed: %s", e)
        raise HTTPException(502, "LLM request failed")
    except ValueError:
        log.exception("LLM returned invalid JSON")
        raise HTTPException(502, "LLM returned invalid JSON")


# Print pipeline (ADR-005): vector text + CMYK/PDF-X-4 PDF and preflight from the browser's print snapshot

class PrintRun(BaseModel):
    t: str = Field(max_length=200)
    x: float
    y: float
    w: float = Field(ge=0)
    h: float = Field(ge=0)
    base: float
    size: float = Field(gt=0, le=5000)
    font: str = Field(max_length=60)
    weight: int = Field(default=400, ge=100, le=1000)
    italic: bool = False
    colour: str = Field(default="#000000", max_length=7)
    el: Optional[str] = Field(default=None, max_length=40)


class PrintImage(BaseModel):
    el: Optional[str] = Field(default=None, max_length=40)
    nat_w: int = Field(ge=1, le=100000)
    nat_h: int = Field(ge=1, le=100000)
    w: float = Field(gt=0)
    h: float = Field(gt=0)


class PrintJob(BaseModel):
    width_mm: float = Field(ge=10, le=5000)
    height_mm: float = Field(ge=10, le=5000)
    bleed_mm: float = Field(default=3, ge=0, le=10)
    safe_mm: float = Field(default=5, ge=0, le=100)
    colour: Literal["cmyk", "rgb"] = "cmyk"
    marks: bool = True
    art: str = Field(max_length=60_000_000)                 # data URL of the art layer
    art_dpi: int = Field(default=300, ge=36, le=1200)
    export_dpi: Optional[int] = Field(default=None, ge=36, le=1200)     # preflight: the dpi the PDF will use
    css_w: float = Field(gt=0)
    css_h: float = Field(gt=0)
    runs: List[PrintRun] = Field(default_factory=list, max_length=4000)
    images: List[PrintImage] = Field(default_factory=list, max_length=60)
    raster_text: List[Dict[str, str]] = Field(default_factory=list, max_length=300)
    title: str = Field(default="Design", max_length=120)


_print_slot = threading.BoundedSemaphore(1)              # one print job at a time keeps us inside 512 MB
_print_hits: Dict[str, List[float]] = {}
PRINT_PER_MINUTE = int(os.getenv("PRINT_PER_MINUTE") or "12")


def _print_guard(request: Request):
    # printing uses no AI, so it has its own limit and doesn't spend the shared AI quota
    now, cid = time.time(), client_id(request)
    hits = [t for t in _print_hits.get(cid, []) if now - t < 60]
    if len(hits) >= PRINT_PER_MINUTE:
        return JSONResponse(status_code=429, content={"error": "rate_limited", "detail": "Too many print requests. Please wait a minute."})
    _print_hits[cid] = hits + [now]
    if len(_print_hits) > 5000:
        _print_hits.clear()
    if not _print_slot.acquire(timeout=45):
        return JSONResponse(status_code=503, content={"error": "busy", "detail": "The print server is busy. Try again in a moment."})
    return None


@app.post("/print/preflight")
def print_preflight(job: PrintJob, request: Request):
    blocked = _print_guard(request)
    if blocked:
        return blocked
    try:
        import preflight
        import print_pdf
        j = job.model_dump()
        art = print_pdf.decode_art(job.art)
        return preflight.run(j, art, print_pdf.art_to_cmyk(art) if job.colour == "cmyk" else None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        _print_slot.release()


@app.post("/print/pdf")
def print_document(job: PrintJob, request: Request):
    blocked = _print_guard(request)
    if blocked:
        return blocked
    try:
        import preflight
        import print_pdf
        j = job.model_dump()
        art = print_pdf.decode_art(job.art)
        report = preflight.run(j, art, print_pdf.art_to_cmyk(art) if job.colour == "cmyk" else None)
        try:
            pdf, info = print_pdf.build_pdf(j, art)
        except print_pdf.FontUnavailable as e:
            return JSONResponse(status_code=422, content={"error": "font_unavailable", "detail": f"Couldn't fetch the font {e} for embedding."})
        return {"pdf": base64.b64encode(pdf).decode("ascii"), "info": info, "preflight": report}
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        _print_slot.release()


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
MAX_PNG_BYTES = 8 * 1024 * 1024
MAX_PNG_ENTRIES = 20  # bounds memory on the 512 MB free instance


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
    if len(data) > MAX_PNG_BYTES:
        raise HTTPException(413, "Image too large")
    while len(PNG_STORE) >= MAX_PNG_ENTRIES:  # evict oldest
        PNG_STORE.pop(min(PNG_STORE, key=lambda k: PNG_STORE[k]["ts"]), None)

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
