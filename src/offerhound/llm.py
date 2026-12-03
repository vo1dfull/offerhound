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


class LLM:
    def __init__(self, cfg: LLMConfig) -> None:
        self.cfg = cfg

    @property
    def configured(self) -> bool:
        return self.cfg.provider != "none"

    @property
    def is_local(self) -> bool:
        return any(h in (self.cfg.base_url or "") for h in ("localhost", "127.0.0.1", "0.0.0.0"))  # noqa: S104

    @property
    def enabled(self) -> bool:
        """Configured AND usable. A cloud provider without a key quietly stays off,
        so a fresh install works out of the box and AI turns on the moment you add a key."""
        return self.configured and (self.is_local or bool(self.cfg.api_key()))

    def complete(self, system: str, user: str, max_tokens: int = 1500) -> str:
        if not self.configured:
            raise LLMError('No LLM configured (llm.provider = "none").')
        if not self.enabled:
            raise LLMError(f"No API key: add {self.cfg.api_key_env}=... to your .env file.")
        try:
            if self.cfg.provider == "anthropic":
                return self._anthropic(system, user, max_tokens)
            return self._openai(system, user, max_tokens)
        except http.HttpError as e:
            raise LLMError(_friendly(e, self.cfg)) from None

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
    def _openai(self, system: str, user: str, max_tokens: int) -> str:
        url = self.cfg.base_url.rstrip("/") + "/chat/completions"
        headers = {}
        key = self.cfg.api_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        payload = {
            "model": self.cfg.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": self.cfg.temperature,
            "max_tokens": max_tokens,
        }
        data = http.post_json(url, payload, headers=headers, timeout=self.cfg.timeout_seconds, retries=2)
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
            f"{base}/v1/messages", payload, headers=headers, timeout=self.cfg.timeout_seconds, retries=2
        )
        try:
            return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
        except (KeyError, TypeError):
            raise LLMError(f"Unexpected response from Anthropic: {str(data)[:300]}") from None


def _friendly(e: http.HttpError, cfg: LLMConfig) -> str:
    if e.status in (401, 403):
        return f"The LLM provider rejected your API key. Check {cfg.api_key_env} in your .env file."
    if e.status == 404:
        return (
            f"Model or endpoint not found. Check llm.base_url ({cfg.base_url}) and llm.model ({cfg.model})."
        )
    if e.status == 429:
        return "LLM rate limit hit. Wait a bit, or lower llm.max_scores_per_run."
    if e.status is None and "localhost" in (cfg.base_url or ""):
        return f"Can't reach {cfg.base_url}. Is Ollama/LM Studio running?"
    return f"LLM request failed: {e}"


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
