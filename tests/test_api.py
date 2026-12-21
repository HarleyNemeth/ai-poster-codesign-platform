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


def gen(client, text, poster=None, **kw):
    """One /chat turn (the router, rate limits and error mapping sit in front of every AI endpoint)."""
    return client.post("/chat", json={"message": text, "poster": poster or {}}, **kw)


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


def test_rate_limit_maps_to_429(client, monkeypatch):
    class Limited:
        def complete(self, payload):
            raise main.LLMError(429, "Too many requests")

    monkeypatch.setenv("LLM_API_KEY", "test-token")
    monkeypatch.setattr(main, "get_llm", lambda: Limited())
    r = gen(client, "festival")
    assert r.status_code == 429
    assert r.json()["error"] == "rate_limited"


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
            return '{"intent": "other"}'

    flaky = Flaky()
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(main, "FALLBACK_MODELS", ["quota-model", "fast-model"])
    monkeypatch.setattr(main, "get_llm", lambda: flaky)
    assert gen(client, "meetup").status_code == 200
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


# ---------- provider router, cooldowns, rate limits ----------

def test_open_weight_provider_tried_before_custom(client, monkeypatch):
    calls = []

    class Groq:
        def complete(self, payload):
            calls.append(("groq", payload["model"]))
            raise main.LLMError(429, "quota")

    class Custom:
        def complete(self, payload):
            calls.append(("custom", payload["model"]))
            return '{"intent": "other"}'

    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("GROQ_MODELS", "m1,m2")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(main, "FALLBACK_MODELS", [])
    main._preset_clients["groq"] = Groq()
    monkeypatch.setattr(main, "get_llm", lambda: Custom())
    assert gen(client, "meetup").status_code == 200
    assert calls == [("groq", "m1"), ("groq", "m2"), ("custom", main.MODEL_NAME)]


def test_quota_hit_model_is_skipped_during_cooldown(client, monkeypatch):
    calls = []

    class Flaky:
        def complete(self, payload):
            calls.append(payload["model"])
            if payload["model"] == main.MODEL_NAME:
                raise main.LLMError(429, "quota")
            return '{"intent": "other"}'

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
    fake = llm({"intent": "other"})
    monkeypatch.setattr(main, "RATE_PER_MINUTE", 2)
    assert gen(client, "a").status_code == 200
    assert gen(client, "b").status_code == 200
    r = gen(client, "c")
    assert r.status_code == 429 and r.json()["error"] == "rate_limited"
    assert len(fake.payloads) == 2  # the limited request never reached the LLM


def test_global_daily_cap(client, llm, monkeypatch):
    llm({"intent": "other"})
    monkeypatch.setattr(main, "GLOBAL_PER_DAY", 1)
    assert gen(client, "a").status_code == 200
    r = gen(client, "c", headers={"X-Forwarded-For": "9.9.9.9"})
    assert r.status_code == 429


def test_invalid_json_or_json_mode_failure_tries_next_model(client, monkeypatch):
    calls = []

    class Groq:
        def complete(self, payload):
            calls.append(payload["model"])
            if payload["model"] == "m1":
                return "Sure! Here is your poster plan."       # not JSON
            if payload["model"] == "m2":
                raise main.LLMError(400, 'LLM HTTP 400: {"error":{"code":"json_validate_failed"}}')
            return '{"intent": "other"}'

    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("GROQ_MODELS", "m1,m2,m3")
    main._preset_clients["groq"] = Groq()
    assert gen(client, "meetup").status_code == 200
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
    monkeypatch.setattr(main, "get_llm", lambda: FakeLLM({"intent": "other"}))
    assert gen(client, "meetup").status_code == 200
    assert calls == [("groq", "m1")]  # rest of the failing provider skipped
    assert gen(client, "meetup").status_code == 200
    assert calls == [("groq", "m1")]  # a rejected key benches the whole provider on later requests too


# ---------- image proxy hardening ----------

PUBLIC = [(2, 1, 6, "", ("93.184.216.34", 443))]
PRIVATE = [(2, 1, 6, "", ("127.0.0.1", 443))]


def test_img_proxy_pins_the_checked_address_against_dns_rebinding(client, monkeypatch):
    """The first lookup (the check) says public, the next says 127.0.0.1: the connection must never go internal."""
    answers = iter([PUBLIC, PRIVATE, PRIVATE, PRIVATE])
    monkeypatch.setattr(main.socket, "getaddrinfo", lambda *a, **k: next(answers))
    attempted = []

    def fake_connect(self, host, port, **kw):
        attempted.append(host)
        raise main.httpcore.ConnectError("blocked in test")
    monkeypatch.setattr(main.httpcore.SyncBackend, "connect_tcp", fake_connect)
    r = client.get("/img-proxy", params={"url": "https://rebind.example/a.png"})
    assert r.status_code == 502
    assert "127.0.0.1" not in attempted and attempted == []


def _proxy_serving(monkeypatch, body: bytes, ctype="image/png"):
    monkeypatch.setattr(main.socket, "getaddrinfo", lambda *a, **k: PUBLIC)
    monkeypatch.setattr(main, "_PublicOnlyTransport",
                        lambda: main.httpx.MockTransport(lambda req: main.httpx.Response(200, content=body,
                                                                                         headers={"content-type": ctype})))


def test_img_proxy_serves_raster_images_with_safe_headers(client, monkeypatch):
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    _proxy_serving(monkeypatch, png, "application/octet-stream")
    r = client.get("/img-proxy", params={"url": "https://img.example/a"})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content == png
    assert r.headers["x-content-type-options"] == "nosniff" and "sandbox" in r.headers["content-security-policy"]


def test_img_proxy_rejects_svg_and_html(client, monkeypatch):
    for body, ctype in ((b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "image/svg+xml"),
                        (b"<html><script>alert(1)</script></html>", "image/png")):
        _proxy_serving(monkeypatch, body, ctype)
        assert client.get("/img-proxy", params={"url": "https://img.example/a"}).status_code == 415


def test_img_proxy_caps_the_download(client, monkeypatch):
    _proxy_serving(monkeypatch, b"\xff\xd8\xff" + b"\x00" * (main.MAX_IMAGE_BYTES + 10), "image/jpeg")
    assert client.get("/img-proxy", params={"url": "https://img.example/a.jpg"}).status_code == 413
