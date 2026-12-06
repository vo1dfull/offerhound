"""Tiny, polite HTTP client on top of urllib.

* retries 429/5xx/network errors with exponential backoff + jitter
* honours Retry-After
* per-host minimum interval so we never hammer anyone
* 404 is raised immediately as NotFound (used by ATS discovery)
* respects HTTPS_PROXY / system proxies like the rest of urllib
* in the browser version (Pyodide) requests go through the browser instead
"""

from __future__ import annotations

import gzip
import json
import random
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar
from urllib.parse import urlparse

from offerhound import __version__

USER_AGENT = f"offerhound/{__version__} (open-source personal job search tool)"
MAX_BODY_BYTES = 25 * 1024 * 1024  # never read unbounded responses
# Python compiled to WebAssembly has no sockets and no threads.
IN_BROWSER = sys.platform == "emscripten"
# The browser sets these itself and refuses them from a page.
_BROWSER_OWNED = {"user-agent", "accept-encoding", "content-length", "host", "connection"}

T = TypeVar("T")
R = TypeVar("R")


class HttpError(Exception):
    def __init__(self, url: str, status: int | None, message: str) -> None:
        super().__init__(f"{status or 'network'} error for {url}: {message}")
        self.url = url
        self.status = status
        self.detail = message


class NotFound(HttpError):
    pass


class TooSlow(HttpError):
    """Nothing came back within the time limit."""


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


def each(fn: Callable[[T], R], items: Iterable[T], workers: int = 6) -> Iterator[R]:
    """``fn`` over ``items``, a few at a time. One by one in the browser."""
    if IN_BROWSER:
        for item in items:
            yield fn(item)
        return
    with ThreadPoolExecutor(max_workers=workers) as pool:
        yield from pool.map(fn, items)


def _decode(body: bytes, encoding: str | None) -> bytes:
    if encoding == "gzip":
        return gzip.decompress(body)
    if encoding == "deflate":
        return zlib.decompress(body)
    return body


Reply = tuple[int, bytes, Callable[[str], Any]]  # status, body, header lookup


def _send(url: str, method: str, data: bytes | None, headers: dict[str, str], timeout: float) -> Reply:
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(MAX_BODY_BYTES + 1)
            if len(body) > MAX_BODY_BYTES:
                raise HttpError(url, resp.status, "response too large")
            return resp.status, _decode(body, resp.headers.get("Content-Encoding")), resp.headers.get
    except urllib.error.HTTPError as e:
        try:
            detail = e.read(500)
        except Exception:
            detail = b""
        return e.code, detail or str(e.reason).encode(), e.headers.get


def _browser_send(
    url: str, method: str, data: bytes | None, headers: dict[str, str], timeout: float
) -> Reply:
    # A synchronous XMLHttpRequest: allowed in a Web Worker, which is where the browser version runs.
    from js import XMLHttpRequest  # type: ignore[import-not-found]
    from pyodide.ffi import to_js  # type: ignore[import-not-found]

    xhr = XMLHttpRequest.new()
    xhr.open(method, url, False)
    xhr.responseType = "arraybuffer"
    xhr.timeout = int(timeout * 1000)
    for k, v in headers.items():
        if k.lower() not in _BROWSER_OWNED:
            xhr.setRequestHeader(k, v)
    began = time.monotonic()
    try:
        xhr.send(to_js(data) if data is not None else None)
        status = xhr.status
    except Exception:
        status = 0
    if not status:
        if time.monotonic() - began >= timeout - 0.5:
            raise TooSlow(url, None, f"no answer within {timeout:.0f} seconds")
        # CORS refusals and being offline look the same from inside a page
        raise HttpError(
            url,
            None,
            "the browser couldn't read it. Either you're offline or the site doesn't let other "
            "web pages read it (for a job page: paste the description instead)",
        )
    body = xhr.response.to_bytes() if xhr.response else b""
    if len(body) > MAX_BODY_BYTES:
        raise HttpError(url, status, "response too large")
    return status, body, xhr.getResponseHeader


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
    send = _browser_send if IN_BROWSER else _send

    attempt = 0
    while True:
        attempt += 1
        _wait_for_host(url)
        try:
            status, body, header = send(url, method, data, hdrs, timeout)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if method == "POST" and isinstance(getattr(e, "reason", e), TimeoutError):
                # POSTs are AI calls: asking again means waiting just as long again
                raise TooSlow(url, None, f"no answer within {timeout:.0f} seconds") from None
            if attempt > retries:
                raise HttpError(url, None, str(getattr(e, "reason", e))) from None
            wait = _backoff(attempt)
        else:
            if status < 400:
                return body
            if status == 404:
                raise NotFound(url, 404, "not found")
            retryable = status == 429 or 500 <= status < 600
            if not retryable or attempt > retries:
                raise HttpError(url, status, body[:500].decode("utf-8", "replace"))
            wait = _retry_after(header("Retry-After")) or _backoff(attempt)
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
