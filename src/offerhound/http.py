"""Tiny, polite HTTP client on top of urllib.

* retries 429/5xx/network errors with exponential backoff + jitter
* honours Retry-After
* per-host minimum interval so we never hammer anyone
* 404 is raised immediately as NotFound (used by ATS discovery)
* respects HTTPS_PROXY / system proxies like the rest of urllib
"""

from __future__ import annotations

import gzip
import json
import random
import threading
import time
import urllib.error
import urllib.request
import zlib
from typing import Any
from urllib.parse import urlparse

from offerhound import __version__

USER_AGENT = f"offerhound/{__version__} (open-source personal job search tool)"
MAX_BODY_BYTES = 25 * 1024 * 1024  # never read unbounded responses


class HttpError(Exception):
    def __init__(self, url: str, status: int | None, message: str) -> None:
        super().__init__(f"{status or 'network'} error for {url}: {message}")
        self.url = url
        self.status = status


class NotFound(HttpError):
    pass


_host_lock = threading.Lock()
_host_next_slot: dict[str, float] = {}
MIN_INTERVAL_PER_HOST = 0.35  # seconds


def _wait_for_host(url: str) -> None:
    host = urlparse(url).netloc
    with _host_lock:
        now = time.monotonic()
        slot = max(now, _host_next_slot.get(host, 0.0))
        _host_next_slot[host] = slot + MIN_INTERVAL_PER_HOST
    delay = slot - time.monotonic()
    if delay > 0:
        time.sleep(delay)


def _decode(body: bytes, encoding: str | None) -> bytes:
    if encoding == "gzip":
        return gzip.decompress(body)
    if encoding == "deflate":
        return zlib.decompress(body)
    return body


def request(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 25.0,
    retries: int = 3,
) -> bytes:
    if not url.startswith(("https://", "http://")):
        raise HttpError(url, None, "only http(s) URLs are allowed")
    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
        "Accept-Encoding": "gzip, deflate",
    }
    if headers:
        hdrs.update(headers)

    attempt = 0
    while True:
        attempt += 1
        _wait_for_host(url)
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read(MAX_BODY_BYTES + 1)
                if len(body) > MAX_BODY_BYTES:
                    raise HttpError(url, resp.status, "response too large")
                return _decode(body, resp.headers.get("Content-Encoding"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotFound(url, 404, "not found") from None
            retryable = e.code == 429 or 500 <= e.code < 600
            if not retryable or attempt > retries:
                detail = ""
                try:
                    detail = e.read(500).decode("utf-8", "replace")
                except Exception:  # noqa: S110
                    pass
                raise HttpError(url, e.code, detail or e.reason) from None
            wait = _retry_after(e.headers.get("Retry-After")) or _backoff(attempt)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt > retries:
                raise HttpError(url, None, str(getattr(e, "reason", e))) from None
            wait = _backoff(attempt)
        time.sleep(min(wait, 60))


def _backoff(attempt: int) -> float:
    return (2 ** (attempt - 1)) + random.uniform(0, 0.75)  # noqa: S311


def _retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def get_json(url: str, **kw: Any) -> Any:
    body = request(url, **kw)
    try:
        return json.loads(body.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise HttpError(url, None, f"invalid JSON: {e}") from None


def get_text(url: str, **kw: Any) -> str:
    return request(url, **kw).decode("utf-8", "replace")


def post_json(url: str, payload: Any, headers: dict[str, str] | None = None, **kw: Any) -> Any:
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    body = request(url, method="POST", data=json.dumps(payload).encode(), headers=hdrs, **kw)
    if not body:
        return None
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return body.decode("utf-8", "replace")
