"""Launch a Chromium-family browser through Playwright, with sensible fallbacks.

Playwright's bundled Chromium needs a separate ~150 MB download
(`playwright install chromium`). Most people already have Chrome or Edge, and
every Windows machine has Edge, so when the configured browser isn't there we
quietly try the installed ones instead of failing.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from typing import Any

_working_channel: str | None = None


def candidate_channels(configured: str = "") -> list[str]:
    """Channels to try, in order. "" means Playwright's bundled Chromium."""
    installed = ["msedge", "chrome"] if os.name == "nt" else ["chrome", "msedge"]
    order = [configured] if configured else [""]
    order += ["", *installed]
    if _working_channel is not None:
        order.insert(0, _working_channel)
    return list(dict.fromkeys(order))


def _missing_browser(err: Exception) -> bool:
    msg = str(err).lower()
    return any(
        s in msg
        for s in (
            "executable doesn't exist",
            "is not found at",
            "chromium distribution",
            "not installed",
            "no such file",
            "failed to launch",
        )
    )


def _try(fn: Callable[[str], Any], configured: str) -> tuple[Any, str]:
    global _working_channel
    last: Exception | None = None
    for channel in candidate_channels(configured):
        try:
            result = fn(channel)
        except Exception as e:  # Playwright raises its own Error type; keep this import-free
            if not _missing_browser(e):
                raise
            last = e
            continue
        _working_channel = channel
        return result, channel
    hint = (
        "No browser found for Playwright. Run `playwright install chromium`, "
        "or install Chrome / Edge"
        + (" (Edge ships with Windows, so this is unusual)" if sys.platform == "win32" else "")
        + "."
    )
    raise RuntimeError(f"{hint} Last error: {str(last).splitlines()[0] if last else 'unknown'}")


def launch(p: Any, configured: str = "", **kwargs: Any) -> tuple[Any, str]:
    """``p.chromium.launch`` with fallbacks. Returns (browser, channel_used)."""
    return _try(lambda ch: p.chromium.launch(channel=ch or None, **kwargs), configured)


def launch_persistent(p: Any, user_data_dir: str, configured: str = "", **kwargs: Any) -> tuple[Any, str]:
    """``p.chromium.launch_persistent_context`` with fallbacks. Returns (context, channel_used)."""
    return _try(
        lambda ch: p.chromium.launch_persistent_context(user_data_dir, channel=ch or None, **kwargs),
        configured,
    )


def describe(channel: str) -> str:
    return {"": "Playwright Chromium", "msedge": "Microsoft Edge", "chrome": "Google Chrome"}.get(
        channel, channel
    )
