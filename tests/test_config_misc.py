from importlib import resources

import pytest

from offerhound import discover
from offerhound.config import ConfigError, load_config, load_env, load_profile
from offerhound.llm import LLM, extract_json


def test_example_files_load(tmp_path):
    pkg = resources.files("offerhound") / "examples"
    c = tmp_path / "c.toml"
    c.write_text((pkg / "config.example.toml").read_text(encoding="utf-8"), encoding="utf-8")
    cfg = load_config(c)
    assert len(cfg.tracks) == 2 and cfg.companies
    assert all(co.ats != "auto" and co.slug for co in cfg.companies), "example ships verified boards only"
    p = tmp_path / "p.toml"
    p.write_text((pkg / "profile.example.toml").read_text(encoding="utf-8"), encoding="utf-8")
    prof = load_profile(p)
    assert prof.todo_fields(), "template should be full of TODOs"


def test_typo_gets_a_suggestion(tmp_path, home):
    text = home.config.read_text().replace("max_years_experience", "max_year_experience")
    home.config.write_text(text)
    with pytest.raises(ConfigError, match="did you mean 'max_years_experience'"):
        load_config(home.config)


@pytest.mark.parametrize(
    "patch, msg",
    [
        (('provider = "none"', 'provider = "chatgpt"'), "llm.provider"),
        (('provider = "none"', 'provider = "openai_compatible"\nmodel = "x"'), "base_url"),
        (("weight = 0.8", "weight = 7"), "weight"),
        (("min_score = 45", "min_score = 450"), "min_score"),
        (("max_age_days = 30", 'max_age_days = "thirty"'), "whole number"),
        (('ats = "lever"\nslug = "dreamsports"', 'ats = "lever"'), "slug is required"),
    ],
)
def test_validation_errors(home, patch, msg):
    home.config.write_text(home.config.read_text().replace(*patch, 1))
    with pytest.raises(ConfigError, match=msg):
        load_config(home.config)


def test_bad_toml_is_explained(home):
    home.config.write_text("[[tracks]\nname=")
    with pytest.raises(ConfigError, match="not valid TOML"):
        load_config(home.config)


def test_profile_helpers(profile):
    ids = [b[0] for b in profile.bullets()]
    assert ids == ["e0b0", "e0b1", "e0b2", "e0b3"]
    assert "194,607" in profile.corpus()
    assert profile.todo_fields() == []
    assert "Python" in profile.all_skills()


def test_env_loader_never_overrides(tmp_path, monkeypatch):
    monkeypatch.setenv("OH_A", "keep")
    monkeypatch.delenv("OH_B", raising=False)
    f = tmp_path / ".env"
    f.write_text('# comment\nOH_A=replace\nexport OH_B="quoted value"\nbroken line\n')
    load_env(f)
    import os

    assert os.environ["OH_A"] == "keep" and os.environ["OH_B"] == "quoted value"


def test_llm_enabled_rules(cfg, monkeypatch):
    cfg.llm.provider = "openai_compatible"
    cfg.llm.base_url = "https://api.groq.com/openai/v1"
    cfg.llm.model = "m"
    monkeypatch.delenv("OFFERHOUND_API_KEY", raising=False)
    assert LLM(cfg.llm).configured and not LLM(cfg.llm).enabled
    monkeypatch.setenv("OFFERHOUND_API_KEY", "k")
    assert LLM(cfg.llm).enabled
    monkeypatch.delenv("OFFERHOUND_API_KEY")
    cfg.llm.base_url = "http://localhost:11434/v1"
    assert LLM(cfg.llm).enabled  # local models need no key


def test_llm_wire_formats(cfg, monkeypatch):
    sent = {}

    def fake_post(url, payload, headers=None, **kw):
        sent.update(url=url, payload=payload, headers=headers or {})
        if "anthropic" in url:
            return {"content": [{"type": "text", "text": "hello"}]}
        return {"choices": [{"message": {"content": "hi"}}]}

    monkeypatch.setattr("offerhound.http.post_json", fake_post)
    monkeypatch.setenv("OFFERHOUND_API_KEY", "secret")
    cfg.llm.provider, cfg.llm.base_url, cfg.llm.model = "openai_compatible", "https://x.test/v1/", "m"
    assert LLM(cfg.llm).complete("sys", "user") == "hi"
    assert sent["url"] == "https://x.test/v1/chat/completions"
    assert sent["headers"]["Authorization"] == "Bearer secret"
    assert sent["payload"]["messages"][0] == {"role": "system", "content": "sys"}
    cfg.llm.provider, cfg.llm.base_url = "anthropic", ""
    assert LLM(cfg.llm).complete("sys", "user") == "hello"
    assert sent["url"] == "https://api.anthropic.com/v1/messages"
    assert sent["headers"]["x-api-key"] == "secret" and sent["payload"]["system"] == "sys"


def test_llm_friendly_errors(cfg, monkeypatch):
    from offerhound import http
    from offerhound.llm import LLMError

    def deny(*a, **k):
        raise http.HttpError("u", 401, "nope")

    monkeypatch.setattr("offerhound.http.post_json", deny)
    monkeypatch.setenv("OFFERHOUND_API_KEY", "bad")
    cfg.llm.provider, cfg.llm.base_url, cfg.llm.model = "openai_compatible", "https://x.test/v1", "m"
    with pytest.raises(LLMError, match="rejected your API key"):
        LLM(cfg.llm).complete("s", "u")

    def unreachable(*a, **k):
        raise http.HttpError("u", None, "for a job page: paste the description instead")

    monkeypatch.setattr("offerhound.http.post_json", unreachable)
    with pytest.raises(LLMError) as e:
        LLM(cfg.llm).complete("s", "u")
    assert "Couldn't reach https://x.test/v1" in str(e.value) and "job page" not in str(e.value)
    cfg.llm.base_url = "http://localhost:11434/v1"
    with pytest.raises(LLMError, match="Is Ollama or LM Studio running"):
        LLM(cfg.llm).complete("s", "u")


def test_an_ai_that_never_answers_is_asked_once(cfg, monkeypatch):
    from offerhound import http
    from offerhound.llm import LLMError

    waits = []

    def silent(url, method, data, headers, timeout):
        waits.append(timeout)
        raise TimeoutError("timed out")

    monkeypatch.setattr(http, "_send", silent)
    monkeypatch.setattr(http, "_browser_send", silent)
    monkeypatch.setenv("OFFERHOUND_API_KEY", "k")
    cfg.llm.provider, cfg.llm.base_url, cfg.llm.model = "openai_compatible", "https://x.test/v1", "m"
    with pytest.raises(LLMError, match="no answer within 120 seconds"):
        LLM(cfg.llm).complete("s", "u")
    # in the browser everything else waits for it, so it gets less time
    monkeypatch.setattr(http, "IN_BROWSER", True)
    with pytest.raises(LLMError, match="no answer within 60 seconds"):
        LLM(cfg.llm).complete("s", "u")
    assert waits == [120, 60]


@pytest.mark.parametrize(
    "text",
    [
        '{"score": 80}',
        'Sure! Here you go:\n```json\n{"score": 80}\n```',
        'Thinking... {"note": "a } inside a string", "score": 80} trailing',
        'garbage {not json} then {"score": 80}',
    ],
)
def test_extract_json(text):
    assert extract_json(text)["score"] == 80


def test_extract_json_fails_cleanly():
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_slug_candidates():
    c = discover.slug_candidates("KRAFTON India")
    assert c[0] == "kraftonindia" and "krafton-india" in c and "krafton" in c
    assert discover.slug_candidates("Riot Games")[:3] == ["riotgames", "riot-games", "riot"]
    assert discover.slug_candidates("!!!") == []


def test_discover_ranks_boards_with_jobs_first():
    table = {("lever", "riotgames"): 0, ("greenhouse", "riotgames"): 12, ("ashby", "riot"): 3}
    hits = discover.discover("Riot Games", probe=lambda ats, slug: table.get((ats, slug)))
    assert (hits[0].ats, hits[0].slug, hits[0].jobs) == ("greenhouse", "riotgames", 12)
    assert hits[-1].jobs == 0
    assert discover.discover("Nobody", probe=lambda a, s: None) == []
