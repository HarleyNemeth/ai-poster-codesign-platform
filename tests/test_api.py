import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import main  # noqa: E402


class FakeLLM:
    """Stands in for OpenAICompatClient; records payloads and returns canned JSON."""

    def __init__(self, reply: dict):
        self.reply = reply
        self.payloads = []

    def complete(self, payload):
        self.payloads.append(payload)
        return json.dumps(self.reply)


PROVIDER_ENV = ["LLM_PROVIDER_ORDER", "GROQ_API_KEY", "GROQ_MODELS", "CLOUDFLARE_API_KEY", "CLOUDFLARE_ACCOUNT_ID",
                "OPENROUTER_API_KEY", "GEMINI_API_KEY", "OLLAMA_BASE_URL"]


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    """Each test starts with no preset providers, no cooldowns and fresh rate-limit budgets."""
    for k in PROVIDER_ENV:
        monkeypatch.delenv(k, raising=False)
    main.reset_cooldowns()
    main.reset_rate_limits()
    main._preset_clients.clear()
    yield
    main.reset_cooldowns()
    main.reset_rate_limits()
    main._preset_clients.clear()


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def llm(monkeypatch):
    def install(reply):
        fake = FakeLLM(reply)
        monkeypatch.setenv("LLM_API_KEY", "test-token")
        monkeypatch.setattr(main, "get_llm", lambda: fake)
        return fake
    return install


def gen(client, text, mode="plan", prev=None):
    return client.post("/generate", json={
        "conversation": [{"role": "user", "content": text}],
        "prev_data": prev,
        "mode": mode,
    })


def test_health(client, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["llm_configured"] is False


def test_pages_served(client):
    assert client.get("/").status_code == 200
    assert "Poster <em>Co‑Designer</em>" in client.get("/").text
    assert client.get("/poster.html").status_code == 200
    assert client.get("/static/poster.js").status_code == 200
    assert client.get("/static/chat.js").status_code == 200


def test_no_token_gives_503(client, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    assert gen(client, "a bake sale").status_code == 503


def test_plan_returns_valid_template(client, llm):
    llm({"template_suggestion": "vibrant", "palette_suggestion": "brand_safe", "template_rationale": "x"})
    body = gen(client, "Summer festival").json()
    assert body["template_suggestion"] == "vibrant"
    assert body["ask_government_guidelines"] is True


def test_plan_accepts_dark_mode_and_forces_palette(client, llm):
    llm({"template_suggestion": "dark_mode", "palette_suggestion": "brand_safe"})
    body = gen(client, "Online gaming tournament").json()
    assert body["template_suggestion"] == "dark_mode"
    assert body["palette_suggestion"] == "dark_mode"
    assert "dark_mode" in main.PLAN_PROMPT


def test_plan_invalid_template_falls_back(client, llm):
    llm({"template_suggestion": "sparkly"})
    assert gen(client, "Something").json()["template_suggestion"] == main.DEFAULT_TEMPLATE


def test_plan_no_longer_forced_to_government_by_keywords(client, llm):
    fake = llm({"template_suggestion": "modern"})
    body = gen(client, "Please follow up: I agree it's a coding workshop").json()
    assert body["template_suggestion"] == "modern"
    assert len(fake.payloads) == 1  # the LLM was actually consulted


def test_government_override_from_prev_data(client, llm):
    fake = llm({"template_suggestion": "modern"})
    body = gen(client, "anything", prev={"government_style": True}).json()
    assert body["template_suggestion"] == "government"
    assert fake.payloads == []


def test_collect_preserves_case(client, llm):
    fake = llm({"event_title": "Nottingham Coding Club"})
    gen(client, "Nottingham Coding Club on Friday", mode="collect")
    sent = fake.payloads[0]["messages"][1]["content"]
    assert sent == "Nottingham Coding Club on Friday"


def test_collect_returns_follow_up_and_persists_template(client, llm):
    llm({"event_title": "Bake Sale", "follow_up": ["date", "time", "location"]})
    body = gen(client, "Bake Sale", mode="collect", prev={"template": "minimal"}).json()
    assert body["follow_up"] == ["date", "time", "location"]
    assert body["event_title"] == "Bake Sale"
    assert body["template_suggestion"] == "minimal"


def test_collect_prompt_requests_cta_fields():
    for field in ("call_to_action", "cta_url", "cta_phone", "cta_email", "organisation_name"):
        assert field in main.COLLECT_PROMPT


def test_rate_limit_maps_to_429(client, monkeypatch):
    class Limited:
        def complete(self, payload):
            raise main.LLMError(429, "Too many requests")

    monkeypatch.setenv("LLM_API_KEY", "test-token")
    monkeypatch.setattr(main, "get_llm", lambda: Limited())
    r = gen(client, "festival")
    assert r.status_code == 429
    assert r.json()["error"] == "rate_limited"


def test_store_png_invalid_gives_400(client):
    assert client.post("/store-png", json={"data_url": "data:text/plain;base64,aGk="}).status_code == 400


def test_store_png_roundtrip_single_use(client):
    png = "data:image/png;base64,iVBORw0KGgo="
    url = client.post("/store-png", json={"data_url": png}).json()["download_url"]
    path = "/" + url.split("/", 3)[3]
    assert client.get(path).status_code == 200
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("url", [
    "not a url",
    "ftp://example.com/a.png",
    "http://127.0.0.1/a.png",
    "http://localhost/a.png",
    "http://169.254.169.254/latest/meta-data",
    "http://10.0.0.1/a.png",
])
def test_img_proxy_rejects_bad_or_private_urls(client, url):
    assert client.get("/img-proxy", params={"url": url}).status_code == 400


def test_openai_compat_client_parses_reply_and_errors(monkeypatch):
    import httpx

    def handler(request):
        assert request.url.path.endswith("/chat/completions")
        assert request.headers["authorization"] == "Bearer k"
        body = json.loads(request.content)
        if body["model"] == "limited":
            return httpx.Response(429, json={"error": "rate"})
        if body["model"] == "plain":
            return httpx.Response(200, text="OK")
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"a": 1}'}}]})

    c = main.OpenAICompatClient("https://llm.test/v1", "k")
    c.http = httpx.Client(transport=httpx.MockTransport(handler), headers={"Authorization": "Bearer k"})
    assert c.complete({"model": "ok"}) == '{"a": 1}'
    with pytest.raises(main.LLMError) as e:
        c.complete({"model": "limited"})
    assert e.value.status_code == 429
    with pytest.raises(main.LLMError) as e:
        c.complete({"model": "plain"})  # the retired GitHub Models endpoint answered "OK"
    assert e.value.status_code == 502


def test_fallback_chain_on_timeout_and_quota(client, monkeypatch):
    class Flaky:
        def __init__(self):
            self.models = []

        def complete(self, payload):
            self.models.append(payload["model"])
            if payload["model"] == main.MODEL_NAME:
                raise main.LLMError(504, "timed out")
            if payload["model"] == "quota-model":
                raise main.LLMError(429, "daily quota")
            return '{"template_suggestion": "minimal"}'

    flaky = Flaky()
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(main, "FALLBACK_MODELS", ["quota-model", "fast-model"])
    monkeypatch.setattr(main, "get_llm", lambda: flaky)
    assert gen(client, "meetup").json()["template_suggestion"] == "minimal"
    assert flaky.models == [main.MODEL_NAME, "quota-model", "fast-model"]


def test_all_models_exhausted_returns_429(client, monkeypatch):
    class Limited:
        calls = 0

        def complete(self, payload):
            Limited.calls += 1
            raise main.LLMError(429, "rate")

    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(main, "FALLBACK_MODELS", ["b", "c"])
    monkeypatch.setattr(main, "get_llm", lambda: Limited())
    assert gen(client, "meetup").status_code == 429
    assert Limited.calls == 3


def test_non_retryable_error_does_not_fall_back(client, monkeypatch):
    class BadRequest:
        calls = 0

        def complete(self, payload):
            BadRequest.calls += 1
            raise main.LLMError(400, "bad request")

    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(main, "FALLBACK_MODELS", ["b"])
    monkeypatch.setattr(main, "get_llm", lambda: BadRequest())
    assert gen(client, "meetup").status_code == 502
    assert BadRequest.calls == 1


def test_parse_json_strict_variants():
    assert main.parse_json_strict('{"a": 1}') == {"a": 1}
    assert main.parse_json_strict('[{"a": 1}]') == {"a": 1}
    assert main.parse_json_strict('Sure! {"a": 1} done') == {"a": 1}
    with pytest.raises(ValueError):
        main.parse_json_strict("[1, 2]")


def test_invalid_model_json_gives_502(client, monkeypatch):
    class Bad:
        def complete(self, payload):
            return "not json at all"

    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(main, "get_llm", lambda: Bad())
    assert gen(client, "x").status_code == 502


# ---------- M0: provider router, cooldowns, rate limits, PNG store cap ----------

def test_open_weight_provider_tried_before_custom(client, monkeypatch):
    calls = []

    class Groq:
        def complete(self, payload):
            calls.append(("groq", payload["model"]))
            raise main.LLMError(429, "quota")

    class Custom:
        def complete(self, payload):
            calls.append(("custom", payload["model"]))
            return '{"template_suggestion": "minimal"}'

    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("GROQ_MODELS", "m1,m2")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(main, "FALLBACK_MODELS", [])
    main._preset_clients["groq"] = Groq()
    monkeypatch.setattr(main, "get_llm", lambda: Custom())
    assert gen(client, "meetup").json()["template_suggestion"] == "minimal"
    assert calls == [("groq", "m1"), ("groq", "m2"), ("custom", main.MODEL_NAME)]


def test_quota_hit_model_is_skipped_during_cooldown(client, monkeypatch):
    calls = []

    class Flaky:
        def complete(self, payload):
            calls.append(payload["model"])
            if payload["model"] == main.MODEL_NAME:
                raise main.LLMError(429, "quota")
            return '{"template_suggestion": "minimal"}'

    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(main, "FALLBACK_MODELS", ["backup"])
    monkeypatch.setattr(main, "get_llm", lambda: Flaky())
    gen(client, "a")
    gen(client, "b")
    assert calls == [main.MODEL_NAME, "backup", "backup"]


def test_health_lists_provider_chain(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(main, "get_llm", lambda: FakeLLM({}))
    body = client.get("/health").json()
    assert body["llm_configured"] is True
    assert [p["name"] for p in body["providers"]] == ["groq", "custom"]
    assert body["model"] == body["providers"][0]["models"][0]


def test_health_reports_deployed_commit(client, monkeypatch):
    monkeypatch.setenv("RENDER_GIT_COMMIT", "f2f63f1abcdef")
    assert client.get("/health").json()["version"] == "f2f63f1"


def test_cloudflare_needs_account_and_ollama_needs_url(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_API_KEY", "c")
    assert [p.name for p in main.get_providers()] == []
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434")
    providers = {p.name: p for p in main.get_providers()}
    assert set(providers) == {"cloudflare", "ollama"}
    assert "/accounts/acct/ai/v1/chat/completions" in providers["cloudflare"].client.url
    assert providers["cloudflare"].json_mode is False
    assert providers["ollama"].client.url == "http://localhost:11434/v1/chat/completions"


def test_per_client_rate_limit(client, llm, monkeypatch):
    fake = llm({"template_suggestion": "minimal"})
    monkeypatch.setattr(main, "RATE_PER_MINUTE", 2)
    assert gen(client, "a").status_code == 200
    assert gen(client, "b").status_code == 200
    r = gen(client, "c")
    assert r.status_code == 429 and r.json()["error"] == "rate_limited"
    assert len(fake.payloads) == 2  # the limited request never reached the LLM


def test_global_daily_cap(client, llm, monkeypatch):
    llm({"template_suggestion": "minimal"})
    monkeypatch.setattr(main, "GLOBAL_PER_DAY", 1)
    assert gen(client, "a").status_code == 200
    r = client.post("/generate", json={"conversation": [], "mode": "plan"}, headers={"X-Forwarded-For": "9.9.9.9"})
    assert r.status_code == 429


def test_png_store_is_bounded(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_PNG_ENTRIES", 3)
    main.PNG_STORE.clear()
    for _ in range(5):
        assert client.post("/store-png", json={"data_url": "data:image/png;base64,iVBORw0KGgo="}).status_code == 200
    assert len(main.PNG_STORE) == 3


def test_invalid_json_or_json_mode_failure_tries_next_model(client, monkeypatch):
    calls = []

    class Groq:
        def complete(self, payload):
            calls.append(payload["model"])
            if payload["model"] == "m1":
                return "Sure! Here is your poster plan."       # not JSON
            if payload["model"] == "m2":
                raise main.LLMError(400, 'LLM HTTP 400: {"error":{"code":"json_validate_failed"}}')
            return '{"template_suggestion": "minimal"}'

    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("GROQ_MODELS", "m1,m2,m3")
    main._preset_clients["groq"] = Groq()
    assert gen(client, "meetup").json()["template_suggestion"] == "minimal"
    assert calls == ["m1", "m2", "m3"]


def test_provider_auth_error_skips_to_next_provider(client, monkeypatch):
    calls = []

    class Groq:
        def complete(self, payload):
            calls.append(("groq", payload["model"]))
            raise main.LLMError(401, "invalid api key")

    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("GROQ_MODELS", "m1,m2")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(main, "FALLBACK_MODELS", [])
    main._preset_clients["groq"] = Groq()
    monkeypatch.setattr(main, "get_llm", lambda: FakeLLM({"template_suggestion": "modern"}))
    assert gen(client, "meetup").json()["template_suggestion"] == "modern"
    assert calls == [("groq", "m1")]  # rest of the failing provider skipped
    assert gen(client, "meetup").json()["template_suggestion"] == "modern"
    assert calls == [("groq", "m1")]  # a rejected key benches the whole provider on later requests too
