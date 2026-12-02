"""Optional push notifications for strong new matches (Discord and/or Telegram)."""

from __future__ import annotations

import os
from typing import Any

from offerhound import http
from offerhound.config import Notify


def _lines(jobs: list[dict[str, Any]]) -> list[str]:
    out = []
    for j in jobs[:10]:
        out.append(
            f"{j.get('score', '?')}/100  {j['title']} @ {j['company']} ({j.get('location') or 'n/a'})\n"
            f"{j.get('url') or j.get('apply_url') or ''}"
        )
    return out


def send(cfg: Notify, jobs: list[dict[str, Any]]) -> list[str]:
    """Send a digest. Returns a list of errors (empty = fine or nothing configured)."""
    if not jobs:
        return []
    errors: list[str] = []
    header = f"offerhound: {len(jobs)} new strong match{'es' if len(jobs) != 1 else ''}"
    body = "\n\n".join(_lines(jobs))

    hook = os.environ.get(cfg.discord_webhook_env, "") if cfg.discord_webhook_env else ""
    if hook:
        if not hook.startswith("https://discord.com/api/webhooks/") and not hook.startswith(
            "https://discordapp.com/api/webhooks/"
        ):
            errors.append("Discord webhook URL doesn't look like a Discord webhook, skipped")
        else:
            try:
                http.post_json(hook, {"content": f"**{header}**\n\n{body}"[:1990]}, retries=1)
            except http.HttpError as e:
                errors.append(f"Discord: {e}")

    token = os.environ.get(cfg.telegram_bot_token_env, "") if cfg.telegram_bot_token_env else ""
    chat = os.environ.get(cfg.telegram_chat_id_env, "") if cfg.telegram_chat_id_env else ""
    if token and chat:
        try:
            http.post_json(
                f"https://api.telegram.org/bot{token}/sendMessage",
                {"chat_id": chat, "text": f"{header}\n\n{body}"[:4000], "disable_web_page_preview": True},
                retries=1,
            )
        except http.HttpError as e:
            # Never echo the token back in logs.
            errors.append(f"Telegram: HTTP {e.status or 'network error'}")
    return errors
