"""Conversation engine tests. Each test encodes a logic error found in the FYP flow
(see docs/PROGRESS.md, 2026-12-21) or a guarantee of the new engine."""
import datetime as dt
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import assistant  # noqa: E402
import main  # noqa: E402

TODAY = dt.date(2026, 12, 21)
BASE = {"template": "minimal", "event_title": "Clay Basics", "date": "2027-03-14", "time": "10:00",
        "location": "Digbeth Arts Hub"}


def model(reply):
    """Fake LLM: records what it was asked and returns a canned interpretation."""
    calls = []

    def call(system, user):
        calls.append((system, user))
        return reply
    call.calls = calls
    return call


def turn(reply, message="msg", poster=None, last=""):
    return assistant.run_turn(model(reply), message, poster, last, TODAY)


# ---- first message with full details is used, not discarded (FYP: plan phase dropped details) ----
def test_first_message_details_and_template_in_one_turn():
    msg = "Jazz Night at The Lamp, Friday 5 Feb 2027 8pm, 10 Sample Street, tickets at lamp.example.com"
    out = turn({"intent": "both", "content": {"event_title": "Jazz Night", "date": "2027-02-05", "time": "20:00",
                "location": "The Lamp, 10 Sample Street", "cta_url": "lamp.example.com", "call_to_action": "Get tickets"},
                "style": {"template": "vibrant"}, "template_reason": "A lively music night."}, msg)
    p = out["poster"]
    assert p["template"] == "vibrant" and p["event_title"] == "Jazz Night"
    assert p["cta_url"] == "https://lamp.example.com"
    assert out["missing"] == []
    assert "Bold" in out["reply"] and "Friday 5 February 2027" in out["reply"]


# ---- the model only gets the new message + current poster, so a generic first line can't win ----
def test_model_sees_current_poster_and_only_the_new_message():
    call = model({"intent": "content", "content": {"date": "2027-03-21"}})
    assistant.run_turn(call, "Actually the date is 21 March", BASE, "", TODAY)
    user = call.calls[0][1]
    assert "TODAY: 2026-12-21 (Monday)" in user
    assert '"event_title": "Clay Basics"' in user
    assert user.strip().endswith("USER'S NEW MESSAGE: Actually the date is 21 March")


def test_correction_replaces_old_value():
    out = turn({"intent": "content", "content": {"date": "2027-03-21"}}, "Actually it's the 21st", BASE)
    assert out["poster"]["date"] == "2027-03-21"
    assert out["changed"] == ["date"]
    assert "Sunday 21 March 2027" in out["reply"]


# ---- style requests apply (FYP TC-08/09/16 failed) ----
def test_style_changes_template_colour_and_title_size():
    out = turn({"intent": "style", "style": {"template": "dark_mode", "accent": "#2E7D32", "title_size": "larger"}},
               "make it dark with a green accent and a bigger title", BASE)
    p = out["poster"]
    assert p["template"] == "dark_mode"
    assert p["colour_scheme"] == {"accent": "#2e7d32"}
    assert p["title_scale"] == pytest.approx(1.15)
    assert "Dark" in out["reply"] and "larger" in out["reply"]


def test_theme_dark_then_light_restores_previous_template():
    p = turn({"intent": "style", "style": {"theme": "dark"}}, "dark please", {**BASE, "template": "modern"})["poster"]
    assert p["template"] == "dark_mode"
    p2 = turn({"intent": "style", "style": {"theme": "light"}}, "back to light", p)["poster"]
    assert p2["template"] == "modern"


def test_title_scale_is_bounded():
    p = dict(BASE, title_scale=2.5)
    assert turn({"intent": "style", "style": {"title_size": "larger"}}, "bigger", p)["poster"]["title_scale"] == 2.5


def test_invalid_style_values_ignored():
    out = turn({"intent": "style", "style": {"template": "sparkly", "accent": "green", "font": "comic"}}, "x", BASE)
    assert out["poster"] == BASE


# ---- details are never lost to keyword heuristics (FYP: "show" triggered refine) ----
def test_message_with_layout_words_still_updates_content():
    out = turn({"intent": "content", "content": {"event_title": "Comedy Show Night"}},
               "It's a comedy show, call it Comedy Show Night, move on", {"template": "vibrant"})
    assert out["poster"]["event_title"] == "Comedy Show Night"


# ---- hallucination guards ----
def test_invented_links_emails_and_phones_are_rejected():
    out = turn({"intent": "content", "content": {"cta_url": "https://tickets.example.com", "cta_email": "a@b.co",
                "cta_phone": "0121 000 0000", "call_to_action": "Book now"}}, "add a booking button", BASE)
    p = out["poster"]
    assert "cta_url" not in p and "cta_email" not in p and "cta_phone" not in p
    assert p["call_to_action"] == "Book now"
    assert "couldn't read it reliably" in out["reply"]


def test_grounded_phone_with_different_spacing_is_kept():
    out = turn({"intent": "content", "content": {"cta_phone": "+44 121 622 6668"}}, "call us on 0121 622 6668", BASE)
    assert out["poster"]["cta_phone"] == "+44 121 622 6668"


def test_bad_date_and_time_formats_rejected_not_stored():
    out = turn({"intent": "content", "content": {"date": "next Friday", "time": "7pm"}}, "next Friday 7pm", BASE)
    assert out["poster"]["date"] == BASE["date"] and out["poster"]["time"] == BASE["time"]
    assert set(out["changed"]) == set()


def test_unknown_fields_and_long_values_are_capped():
    out = turn({"intent": "content", "content": {"event_title": "x" * 500, "evil_field": "<script>"}}, "x", BASE)
    assert len(out["poster"]["event_title"]) == 120 and "evil_field" not in out["poster"]


# ---- removing things is possible (FYP: merge ignored empty values) ----
def test_null_removes_field():
    p = dict(BASE, cta_url="https://a.example", call_to_action="Book")
    out = turn({"intent": "content", "content": {"cta_url": None, "call_to_action": None}}, "remove the button", p)
    assert "cta_url" not in out["poster"] and "call_to_action" not in out["poster"]
    assert "Removed the button text and link" in out["reply"] or "Removed the link and button text" in out["reply"]


# ---- missing info, questions, export, reset, chit-chat ----
def test_missing_fields_reported_by_name():
    out = turn({"intent": "both", "content": {"event_title": "Book Club"}, "style": {"template": "modern"}}, "x", {})
    assert out["missing"] == ["date", "time", "location"]
    assert "Still needed: date, start time and venue." in out["reply"]


def test_first_content_without_model_template_gets_default():
    out = turn({"intent": "content", "content": {"event_title": "Book Club"}}, "Book Club", {})
    assert out["poster"]["template"] == "minimal"


def test_greeting_does_not_create_a_poster():
    out = turn({"intent": "other"}, "hello", {})
    assert out["poster"] == {} and "didn't catch any changes" in out["reply"]
    assert out["suggestions"]  # example prompts offered


def test_question_returns_answer_without_changes():
    out = turn({"intent": "question", "answer": "There are six templates."}, "what templates exist?", BASE)
    assert out["reply"].startswith("There are six templates.") and out["poster"] == BASE


def test_export_and_reset_intents():
    assert turn({"intent": "export"}, "download it", BASE)["action"] == "export"
    out = turn({"intent": "reset"}, "start again", BASE)
    assert out["poster"] == {} and out["missing"] == []


def test_prompt_lists_every_template_and_rules():
    p = assistant.turn_prompt()
    for t in assistant.TEMPLATES:
        assert t in p
    assert "Never invent" in p and "YYYY-MM-DD" in p and "HH:MM" in p


# ---- endpoint ----
class FakeLLM:
    def __init__(self, reply):
        self.reply, self.payloads = reply, []

    def complete(self, payload):
        self.payloads.append(payload)
        return json.dumps(self.reply)


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    for k in ["LLM_PROVIDER_ORDER", "GROQ_API_KEY", "CLOUDFLARE_API_KEY", "CLOUDFLARE_ACCOUNT_ID",
              "OPENROUTER_API_KEY", "GEMINI_API_KEY", "OLLAMA_BASE_URL"]:
        monkeypatch.delenv(k, raising=False)
    main.reset_cooldowns()
    main.reset_rate_limits()
    main._preset_clients.clear()


def test_chat_endpoint_roundtrip(monkeypatch):
    fake = FakeLLM({"intent": "content", "content": {"location": "Moseley Library"}})
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(main, "get_llm", lambda: fake)
    r = TestClient(main.app).post("/chat", json={"message": "at Moseley Library", "poster": BASE})
    assert r.status_code == 200
    assert r.json()["poster"]["location"] == "Moseley Library"
    assert fake.payloads[0]["response_format"] == {"type": "json_object"}


def test_chat_endpoint_errors(monkeypatch):
    client = TestClient(main.app)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    assert client.post("/chat", json={"message": "hi"}).status_code == 503
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(main, "get_llm", lambda: FakeLLM({}))
    assert client.post("/chat", json={"message": "x" * 3000}).status_code == 422
    assert client.post("/chat", json={"message": "hi", "poster": {"a": "x" * 70000}}).status_code == 413


def test_removing_button_text_also_removes_its_link():
    p = dict(BASE, call_to_action="Get tickets", cta_url="https://glee.example.com")
    out = turn({"intent": "content", "content": {"call_to_action": None}}, "remove the ticket button", p)
    assert "cta_url" not in out["poster"] and "call_to_action" not in out["poster"]


def test_template_reason_is_tidied_and_uses_display_names():
    out = turn({"intent": "both", "content": {"event_title": "Laugh Riot"}, "style": {"template": "vibrant"},
                "template_reason": "vibrant suits a loud comedy night out"}, "x", {})
    assert "I've started a **Bold** design. Bold suits a loud comedy night out." in out["reply"]
    out = turn({"intent": "both", "content": {"event_title": "Clay"}, "style": {"template": "modern"},
                "template_reason": "workshop event"}, "x", {})
    assert out["reply"].startswith("I've started an **Editorial** design.\n")
