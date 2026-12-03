"""The browser version's free shared AI: a relay (proxy/) that holds a Gemini key."""

import re

import pytest

from offerhound import http, llm, settings
from offerhound.config import LLMConfig
from offerhound.dashboard import server
from offerhound.llm import LLM, LLMError

RELAY = "https://offerhound-ai.example.workers.dev/v1"


@pytest.fixture
def relay(monkeypatch):
    monkeypatch.setattr(llm, "SHARED_AI_URL", RELAY)
    monkeypatch.setattr(http, "IN_BROWSER", True)


def shared() -> LLM:
    return LLM(
        LLMConfig(
            provider="openai_compatible",
            base_url=RELAY + "/",
            model="gemini-shared",
            api_key_env=settings.KEY_ENV,
        )
    )


def test_only_offered_in_the_browser_once_the_relay_is_up(monkeypatch):
    def offered():
        return [p["key"] for p in server._options()["providers"]]

    monkeypatch.setattr(llm, "SHARED_AI_URL", "")
    assert "shared" not in offered()
    monkeypatch.setattr(http, "IN_BROWSER", True)
    assert "shared" not in offered()  # no relay deployed
    monkeypatch.setattr(llm, "SHARED_AI_URL", RELAY)
    assert offered()[0] == "shared"
    monkeypatch.setattr(http, "IN_BROWSER", False)
    assert "shared" not in offered()  # the relay only answers the website


def test_needs_no_key_and_never_sends_one(relay, monkeypatch):
    monkeypatch.setenv(settings.KEY_ENV, "a-groq-key-saved-earlier-1234")
    sent = {}

    def post(url, payload, headers=None, **kw):
        sent.update(url=url, payload=payload, headers=headers or {}, **kw)
        return {"choices": [{"message": {"content": "ready"}}]}

    monkeypatch.setattr(http, "post_json", post)
    ai = shared()
    assert ai.is_shared and ai.enabled
    assert ai.complete("You are a test.", "hi") == "ready"
    assert sent["url"] == RELAY + "/chat/completions"
    assert "Authorization" not in sent["headers"]  # a key saved for another provider stays home
    assert sent["retries"] == 0  # its 429s mean "your share is used up"


def test_off_outside_the_browser(monkeypatch):
    monkeypatch.setattr(llm, "SHARED_AI_URL", RELAY)
    monkeypatch.setenv(settings.KEY_ENV, "a-groq-key-saved-earlier-1234")
    ai = shared()
    assert ai.is_shared and not ai.enabled
    with pytest.raises(LLMError, match="only works in the browser"):
        ai.complete("s", "u")


@pytest.mark.parametrize(
    ("status", "body", "says"),
    [
        (429, '{"error": "You\'ve used today\'s share of the free AI."}', "You've used today's share"),
        (403, '{"error": "This relay only answers offerhound\'s own website."}', "own website"),
        (502, "<html>bad gateway</html>", "didn't answer (502)"),
        (None, "the browser couldn't read it", "Couldn't reach the free shared AI"),
    ],
)
def test_the_relays_refusals_are_shown_as_written(relay, monkeypatch, status, body, says):
    def post(url, payload, headers=None, **kw):
        raise http.HttpError(url, status, body)

    monkeypatch.setattr(http, "post_json", post)
    with pytest.raises(LLMError, match=re.escape(says)):
        shared().complete("s", "u")


def test_other_providers_keep_their_key_and_retries(relay, monkeypatch):
    monkeypatch.setenv(settings.KEY_ENV, "a-groq-key-saved-earlier-1234")
    sent = {}

    def post(url, payload, headers=None, **kw):
        sent.update(headers=headers or {}, **kw)
        return {"choices": [{"message": {"content": "ok"}}]}

    monkeypatch.setattr(http, "post_json", post)
    groq = LLM(LLMConfig(provider="openai_compatible", base_url="https://api.groq.com/openai/v1", model="m"))
    groq.cfg.api_key_env = settings.KEY_ENV
    assert not groq.is_shared
    groq.complete("s", "u")
    assert sent["headers"]["Authorization"].endswith("1234") and sent["retries"] == 2
