import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import main  # noqa: E402


class FakeLLM:
    """Stands in for ChatCompletionsClient; records payloads and returns canned JSON."""

    def __init__(self, reply: dict):
        self.reply = reply
        self.payloads = []

    def complete(self, payload):
        self.payloads.append(payload)
        msg = SimpleNamespace(content=json.dumps(self.reply))
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def llm(monkeypatch):
    def install(reply):
        fake = FakeLLM(reply)
        monkeypatch.setenv("GITHUB_TOKEN", "test-token")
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
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "llm_configured": False}


def test_pages_served(client):
    assert client.get("/").status_code == 200
    assert "AI Poster Co-Designer" in client.get("/").text
    assert client.get("/poster.html").status_code == 200
    assert client.get("/static/poster.js").status_code == 200
    assert client.get("/static/chat.js").status_code == 200


def test_no_token_gives_503(client, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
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
    from azure.core.exceptions import HttpResponseError

    class Limited:
        def complete(self, payload):
            err = HttpResponseError(message="Too many requests")
            err.status_code = 429
            raise err

    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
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
