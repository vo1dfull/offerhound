"""Reading and writing your setup from the app: hunt choices, AI provider, profile.

Everything still ends up in the same plain files the terminal version uses
(offerhound.toml, profile.toml, .env), so you can switch between the app and a text
editor whenever you like. The API key only ever goes into .env.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
from dataclasses import asdict
from importlib import resources
from pathlib import Path
from typing import Any

from offerhound import http, presets
from offerhound import llm as llm_client
from offerhound.config import ConfigError, LLMConfig, Paths, Profile, _build
from offerhound.text import toml_str

KEY_ENV = "OFFERHOUND_API_KEY"
CHOICES_FILE = "choices.json"

# What the app offers in its AI dropdown. Model names can be changed in the app.
PROVIDERS: dict[str, dict[str, Any]] = {
    # base_url comes from llm.SHARED_AI_URL; only offered in the browser, once that is set
    "shared": {
        "name": "Free shared AI (Gemini, no key)",
        "provider": "openai_compatible",
        "base_url": "",
        "model": "gemini-shared",
        "key_url": "",
        "no_key": True,
        "shared": True,
    },
    "groq": {
        "name": "Groq (free, no card)",
        "provider": "openai_compatible",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "openai/gpt-oss-120b",
        "key_url": "https://console.groq.com/keys",
    },
    "gemini": {
        "name": "Google Gemini (free tier)",
        "provider": "openai_compatible",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "model": "gemini-flash-latest",
        "key_url": "https://aistudio.google.com/apikey",
    },
    "openai": {
        "name": "OpenAI",
        "provider": "openai_compatible",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-5-mini",
        "key_url": "https://platform.openai.com/api-keys",
    },
    "openrouter": {
        "name": "OpenRouter",
        "provider": "openai_compatible",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-oss-120b",
        "key_url": "https://openrouter.ai/keys",
    },
    "anthropic": {
        "name": "Anthropic (Claude)",
        "provider": "anthropic",
        "base_url": "",
        "model": "claude-haiku-5-5",
        "key_url": "https://console.anthropic.com/settings/keys",
    },
    "ollama": {
        "name": "Ollama on this computer (free, private)",
        "provider": "openai_compatible",
        "base_url": "http://localhost:11434/v1",
        "model": "llama3.1:8b",
        "key_url": "",
        "no_key": True,
    },
    "custom": {
        "name": "Other OpenAI-compatible service",
        "provider": "openai_compatible",
        "base_url": "",
        "model": "",
        "key_url": "",
    },
    "none": {"name": "No AI", "provider": "none", "base_url": "", "model": "", "key_url": ""},
}


# --------------------------------------------------------------------------- #
# .env
# --------------------------------------------------------------------------- #


def write_key(env_path: Path, key: str, name: str = KEY_ENV) -> None:
    """Put ``name=key`` in .env (replacing an old value) and in this process's environment.
    An empty key removes it."""
    if any(c in key for c in "\r\n"):
        raise ValueError("the key can't contain line breaks")
    pkg = resources.files("offerhound") / "examples"
    text = (
        env_path.read_text(encoding="utf-8")
        if env_path.exists()
        else (pkg / "env.example").read_text(encoding="utf-8")
    )
    line = f"{name}={key}"
    pattern = re.compile(rf"^\s*{re.escape(name)}\s*=.*$", re.M)
    text = pattern.sub(lambda _: line, text) if pattern.search(text) else text.rstrip() + f"\n{line}\n"
    env_path.write_text(text, encoding="utf-8")
    if key:
        os.environ[name] = key
    else:
        os.environ.pop(name, None)


# --------------------------------------------------------------------------- #
# AI provider
# --------------------------------------------------------------------------- #


def provider_key(llm: LLMConfig) -> str:
    if llm.provider == "none":
        return "none"
    if llm.provider == "anthropic":
        return "anthropic"
    for key, p in PROVIDERS.items():
        url = base_url_of(p)
        if url and url.rstrip("/") == (llm.base_url or "").rstrip("/"):
            return key
    return "custom"


def base_url_of(p: dict[str, Any]) -> str:
    return llm_client.SHARED_AI_URL if p.get("shared") else p["base_url"]


def shared_ai_available() -> bool:
    return http.IN_BROWSER and bool(llm_client.SHARED_AI_URL)


def ai_view(llm: LLMConfig) -> dict[str, Any]:
    key = llm.api_key()
    return {
        "provider": provider_key(llm),
        "model": llm.model,
        "base_url": llm.base_url,
        "has_key": bool(key),
        # enough to recognise which key it is, never enough to use it
        "key_hint": f"...{key[-4:]}" if len(key) >= 12 else ("set" if key else ""),
    }


def _set_table_values(text: str, table: str, values: dict[str, str]) -> str:
    """Replace ``key = ...`` lines inside ``[table]`` (adding any that are missing)."""
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.strip() == f"[{table}]"), None)
    if start is None:
        block = [f"[{table}]"] + [f"{k} = {toml_str(v)}" for k, v in values.items()]
        return text.rstrip() + "\n\n" + "\n".join(block) + "\n"
    end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    todo = dict(values)
    for i in range(start + 1, end):
        m = re.match(r"\s*([A-Za-z_]+)\s*=", lines[i])
        if m and m.group(1) in todo:
            lines[i] = f"{m.group(1)} = {toml_str(todo.pop(m.group(1)))}"
    lines[start + 1 : start + 1] = [f"{k} = {toml_str(v)}" for k, v in todo.items()]
    return "\n".join(lines) + "\n"


def save_ai(
    paths: Paths, provider: str, model: str = "", base_url: str = "", api_key: str | None = None
) -> None:
    """Point offerhound at an AI provider. ``api_key=None`` leaves the saved key alone."""
    if provider not in PROVIDERS:
        raise ValueError(f"unknown AI provider '{provider}'")
    p = PROVIDERS[provider]
    if p.get("shared") and not shared_ai_available():
        raise ValueError("the free shared AI is only in the browser version")
    model = (p["model"] if p.get("shared") else model or p["model"]).strip()
    base_url = (base_url if provider == "custom" else base_url_of(p)).strip()
    if provider == "custom" and not base_url.startswith(("http://", "https://")):
        raise ValueError("give the service's base URL, starting with https://")
    if p["provider"] != "none" and not model:
        raise ValueError("pick a model name")
    text = paths.config.read_text(encoding="utf-8")
    text = _set_table_values(
        text,
        "llm",
        {"provider": p["provider"], "base_url": base_url, "model": model, "api_key_env": KEY_ENV},
    )
    paths.config.write_text(text, encoding="utf-8")
    if api_key is not None:
        write_key(paths.env, api_key.strip())


# --------------------------------------------------------------------------- #
# Hunt choices (roles, level, region, cities...)
# --------------------------------------------------------------------------- #


def load_choices(paths: Paths) -> presets.Choices | None:
    f = paths.home / CHOICES_FILE
    if not f.exists():
        return None
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        known = {fld.name for fld in dataclasses.fields(presets.Choices)}
        return presets.Choices(**{k: v for k, v in data.items() if k in known})
    except (ValueError, TypeError):
        return None


def choices_from(data: dict[str, Any]) -> presets.Choices:
    def strs(v: Any) -> list[str]:
        if isinstance(v, str):
            v = v.split(",")
        return [str(x).strip() for x in v or [] if str(x).strip()][:30]

    c = presets.Choices(
        roles=strs(data.get("roles")) or ["software"],
        level=str(data.get("level") or "entry"),
        region=str(data.get("region") or "anywhere"),
        cities=strs(data.get("cities")),
        remote=bool(data.get("remote", True)),
        hybrid=bool(data.get("hybrid", True)),
        industry=str(data.get("industry") or ""),
    )
    c.validate()
    return c


def save_choices(paths: Paths, c: presets.Choices) -> None:
    """Rebuild offerhound.toml from the choices, keeping the AI provider you picked."""
    paths.home.mkdir(parents=True, exist_ok=True)
    llm: dict[str, str] | None = None
    if paths.config.exists():
        from offerhound.config import load_config

        try:
            cur = load_config(paths.config).llm
            llm = {"provider": cur.provider, "base_url": cur.base_url, "model": cur.model}
        except ConfigError:
            llm = None
        paths.config.replace(paths.config.with_name("offerhound.prev.toml"))
    text = presets.render_config(c)
    if llm:
        text = _set_table_values(text, "llm", llm)
    paths.config.write_text(text, encoding="utf-8")
    remember_choices(paths, c)


def remember_choices(paths: Paths, c: presets.Choices) -> None:
    """Settings shows these; they can't be read back out of offerhound.toml."""
    (paths.home / CHOICES_FILE).write_text(json.dumps(asdict(c), indent=2), encoding="utf-8")


def ensure_home(paths: Paths) -> None:
    """The private folder and the files every setup needs (never overwrites)."""
    from offerhound.db import DB

    paths.home.mkdir(parents=True, exist_ok=True)
    (paths.home / ".gitignore").write_text("*\n", encoding="utf-8")  # never commit this folder
    pkg = resources.files("offerhound") / "examples"
    if not paths.env.exists():
        paths.env.write_text((pkg / "env.example").read_text(encoding="utf-8"), encoding="utf-8")
    if not paths.profile.exists():
        paths.profile.write_text((pkg / "profile.example.toml").read_text(encoding="utf-8"), encoding="utf-8")
    DB(paths.db).close()


# --------------------------------------------------------------------------- #
# Profile
# --------------------------------------------------------------------------- #


def profile_from(data: dict[str, Any]) -> Profile:
    """Build a Profile from what the app sends, with the same strict checks as the file."""
    prof = _build(Profile, data, "profile")
    if not prof.basics.first_name.strip():
        raise ValueError("first name can't be empty")
    return prof


_q = toml_str


def _arr(items: list[str]) -> str:
    if not items:
        return "[]"
    return "[\n" + "".join(f"  {_q(x)},\n" for x in items) + "]"


def render_profile(p: Profile) -> str:
    """profile.toml text for a Profile, every field kept."""
    w = [
        "# Your profile: the ONLY source of truth about you.",
        "# The AI may choose and rephrase what's here, never add to it.",
        "# Edited in the offerhound app. You can also edit this file by hand.",
        "",
        f"certifications = {_arr(p.certifications)}",
        f"achievements = {_arr(p.achievements)}",
        "",
        "[basics]",
    ]
    for f in dataclasses.fields(p.basics):
        w.append(f"{f.name} = {_q(getattr(p.basics, f.name))}")
    for e in p.experience:
        w += ["", "[[experience]]"]
        w += [f"{k} = {_q(getattr(e, k))}" for k in ("company", "title", "start", "end", "location", "url")]
        w.append(f"bullets = {_arr(e.bullets)}")
    for ed in p.education:
        w += ["", "[[education]]"]
        w += [
            f"{k} = {_q(getattr(ed, k))}" for k in ("school", "degree", "start", "end", "location", "grade")
        ]
        w.append(f"details = {_arr(ed.details)}")
    for pr in p.projects:
        w += ["", "[[projects]]", f"name = {_q(pr.name)}", f"url = {_q(pr.url)}"]
        w += [f"tech = {_arr(pr.tech)}", f"bullets = {_arr(pr.bullets)}"]
    w += ["", "[skills]"]
    w += [f"{_q(k or 'core')} = {_arr(v)}" for k, v in p.skills.items()]
    w += ["", "[answers]"]
    for f in dataclasses.fields(p.answers):
        if f.name != "custom":
            w.append(f"{f.name} = {_q(getattr(p.answers, f.name))}")
    w += ["", "[answers.custom]"]
    w += [f"{_q(k)} = {_q(v)}" for k, v in p.answers.custom.items()]
    return "\n".join(w) + "\n"


def save_profile(paths: Paths, p: Profile) -> None:
    """Write profile.toml, keeping the previous one as profile.prev.toml.
    The new file is read back before we trust it; if it doesn't load, the old one returns."""
    from offerhound.config import load_profile

    prev = paths.profile.with_name("profile.prev.toml")
    had_old = paths.profile.exists()
    if had_old:
        paths.profile.replace(prev)
    paths.profile.write_text(render_profile(p), encoding="utf-8")
    try:
        load_profile(paths.profile)
    except ConfigError as e:
        if had_old:
            prev.replace(paths.profile)
        raise ValueError(f"couldn't save your profile ({e}); nothing was changed") from None
