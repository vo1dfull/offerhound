"""Shared helpers for job sources."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from offerhound.text import fold


def iso_date(value: Any) -> str | None:
    """Best-effort conversion of the many date formats sources use to ISO 8601."""
    if value in (None, "", 0):
        return None
    try:
        if isinstance(value, int | float):
            ts = float(value)
            if ts > 10_000_000_000:  # milliseconds
                ts /= 1000
            return datetime.fromtimestamp(ts, UTC).replace(microsecond=0).isoformat()
        s = str(value).strip()
        if s.isdigit():
            return iso_date(int(s))
        s = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC).replace(microsecond=0).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


_REMOTE_RE = re.compile(r"(?<![a-z])(remote|work from home|wfh|anywhere|distributed)(?![a-z])")


def looks_remote(*texts: str | None) -> bool | None:
    joined = fold(" ".join(t for t in texts if t))
    if not joined:
        return None
    if _REMOTE_RE.search(joined):
        return True
    if re.search(r"(?<![a-z])(on-?site|in-?office|onsite)(?![a-z])", joined):
        return False
    return None


def first(*values: Any) -> Any:
    for v in values:
        if v:
            return v
    return values[-1] if values else None
