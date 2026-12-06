"""Provider-agnostic LLM client.

Two wire formats cover basically everything:

* ``openai_compatible``: OpenAI, Gemini (OpenAI-compatible endpoint), Groq,
  OpenRouter, Together, DeepSeek, Mistral, and local servers like Ollama and
  LM Studio. You only change ``base_url`` + ``model``.
* ``anthropic``: Claude via the Messages API.

No SDKs: one HTTPS POST each, so there is nothing to install or break.
"""

from __future__ import annotations

import json
import re
from typing import Any

from offerhound import http
from offerhound.config import LLMConfig


class LLMError(Exception):
    pass


# The browser version's "Free shared AI": a relay that holds a Gemini key so visitors
# don't need one (proxy/ in the repo). The option is hidden while this is empty.
SHARED_AI_URL = ""


class LLM:
    def __init__(self, cfg: LLMConfig) -> None:
        self.cfg = cfg

    @property
    def configured(self) -> bool:
        return self.cfg.provider != "none"

    @property
    def is_local(self) -> bool:
        return _is_local(self.cfg)

    @property
    def is_shared(self) -> bool:
        return bool(SHARED_AI_URL) and (self.cfg.base_url or "").rstrip("/") == SHARED_AI_URL.rstrip("/")

    @property
    def enabled(self) -> bool:
        """Configured AND usable. A cloud provider without a key quietly stays off,
        so a fresh install works out of the box and AI turns on the moment you add a key."""
        if self.is_shared:
            return self.configured and http.IN_BROWSER  # the relay only answers the website
        return self.configured and (self.is_local or bool(self.cfg.api_key()))

    def complete(self, system: str, user: str, max_tokens: int = 1500) -> str:
        if not self.configured:
            raise LLMError('No LLM configured (llm.provider = "none").')
        if not self.enabled:
            if self.is_shared:
                raise LLMError("The free shared AI only works in the browser version. Pick another provider.")
            raise LLMError(f"No API key: add {self.cfg.api_key_env}=... to your .env file.")
        try:
            if self.cfg.provider == "anthropic":
                return self._anthropic(system, user, max_tokens)
            return self._openai(system, user, max_tokens)
        except http.HttpError as e:
            raise LLMError(_shared_error(e) if self.is_shared else _friendly(e, self.cfg)) from None

    def complete_json(self, system: str, user: str, max_tokens: int = 1500) -> dict[str, Any]:
        """Ask for JSON. One automatic repair attempt if the model rambles."""
        text = self.complete(system, user, max_tokens)
        try:
            return extract_json(text)
        except ValueError:
            repair = self.complete(
                "You fix malformed JSON. Reply with ONLY the corrected JSON object, nothing else.",
                f"Return this as one valid JSON object:\n\n{text[:6000]}",
                max_tokens,
            )
            return extract_json(repair)

    # ------------------------------------------------------------------ wire
    def _timeout(self) -> int:
        # in the browser everything waits for this call. A model on your own computer may need to load first.
        if http.IN_BROWSER and not self.is_local:
            return min(self.cfg.timeout_seconds, 60)
        return self.cfg.timeout_seconds

    def _openai(self, system: str, user: str, max_tokens: int) -> str:
        url = self.cfg.base_url.rstrip("/") + "/chat/completions"
        headers = {}
        # a key saved for another provider stays home
        key = "" if self.is_shared else self.cfg.api_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        payload = {
            "model": self.cfg.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": self.cfg.temperature,
            "max_tokens": max_tokens,
        }
        # the relay's 429s mean "your share is used up", which a retry only makes worse
        retries = 0 if self.is_shared else 2
        data = http.post_json(url, payload, headers=headers, timeout=self._timeout(), retries=retries)
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"Unexpected response from {url}: {str(data)[:300]}") from None

    def _anthropic(self, system: str, user: str, max_tokens: int) -> str:
        base = (self.cfg.base_url or "https://api.anthropic.com").rstrip("/")
        key = self.cfg.api_key()
        if not key:
            raise LLMError(
                f"Set your Anthropic API key in the {self.cfg.api_key_env} environment variable or .env"
            )
        payload = {
            "model": self.cfg.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "temperature": self.cfg.temperature,
        }
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
        if http.IN_BROWSER:
            # Anthropic refuses calls from a web page unless the page says it means it
            headers["anthropic-dangerous-direct-browser-access"] = "true"
        data = http.post_json(
            f"{base}/v1/messages", payload, headers=headers, timeout=self._timeout(), retries=2
        )
        try:
            return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
        except (KeyError, TypeError):
            raise LLMError(f"Unexpected response from Anthropic: {str(data)[:300]}") from None


def _is_local(cfg: LLMConfig) -> bool:
    return any(h in (cfg.base_url or "") for h in ("localhost", "127.0.0.1", "0.0.0.0"))  # noqa: S104


def _friendly(e: http.HttpError, cfg: LLMConfig) -> str:
    if isinstance(e, http.TooSlow):
        return f"The AI gave {e.detail}. Try again in a bit, or pick a faster model in Settings."
    where = "in Settings" if http.IN_BROWSER else f"in Settings, or {cfg.api_key_env} in your .env file"
    if e.status in (401, 403):
        return f"The AI provider rejected your API key. Check it {where}."
    if e.status == 404:
        return f"Model or endpoint not found. Check the address ({cfg.base_url}) and the model ({cfg.model})."
    if e.status == 429:
        return "The AI provider's rate limit was hit. Wait a bit, or lower llm.max_scores_per_run."
    if e.status is None:
        host = cfg.base_url or "the AI provider"
        if _is_local(cfg):
            hint = "Is Ollama or LM Studio running?"
            if http.IN_BROWSER:
                hint += " It also has to allow requests from this website."
        else:
            hint = "Check your connection and the address."
            if http.IN_BROWSER:
                hint += (
                    " Some providers don't accept requests from a web page; those need the installed version."
                )
        return f"Couldn't reach {host}. {hint}"
    return f"The AI request failed: {e}"


def _shared_error(e: http.HttpError) -> str:
    # the relay writes its refusals for people ({"error": "..."}), so show them as they are
    try:
        said = json.loads(e.detail).get("error")
    except (ValueError, TypeError, AttributeError):
        said = None
    if isinstance(said, str) and said:
        return said[:300]
    if e.status is None:
        return "Couldn't reach the free shared AI. Check your connection and try again."
    return f"The free shared AI didn't answer ({e.status}). Try again later, or add your own key in Settings."


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def extract_json(text: str) -> dict[str, Any]:
    """Pull the first JSON object out of a model reply (handles fences/preamble)."""
    candidates = [m.strip() for m in _FENCE_RE.findall(text or "")] + [text or ""]
    for cand in candidates:
        start = cand.find("{")
        while start != -1:
            depth, in_str, esc = 0, False, False
            for i in range(start, len(cand)):
                ch = cand[i]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        in_str = False
                    continue
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        try:
                            obj = json.loads(cand[start : i + 1])
                        except json.JSONDecodeError:
                            break
                        if isinstance(obj, dict):
                            return obj
                        break
            start = cand.find("{", start + 1)
    raise ValueError("no JSON object found in model output")
