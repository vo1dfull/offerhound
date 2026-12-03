"""The browser version's side of the app: same routes as the server, no server.

The page runs Python (Pyodide) in a Web Worker and calls ``call`` for each
request the UI makes. Files live in the browser's storage (IndexedDB), which
the worker mounts as the offerhound folder.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from offerhound import settings
from offerhound.config import Paths
from offerhound.dashboard.server import MAX_BODY, Api, App, FileReply

_api: Api | None = None


def start(home: str, on_log: Callable[[str, str], None] | None = None) -> None:
    global _api
    app = App(Paths(Path(home)))
    app.tasks.on_log = on_log
    _api = Api(app)


def call(method: str, path: str, query: str = "", body: str = "") -> str:
    """One request in, one JSON reply out: {"status": ..., "data": ...} or {"status": ..., "file": ...}."""
    if _api is None:
        raise RuntimeError("start() first")

    def read(limit: int = MAX_BODY) -> dict[str, Any]:
        if len(body) > limit:
            raise ValueError("request too large")
        data = json.loads(body or "{}")
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    code, data = _api.respond(method.upper(), path, parse_qs(query), read)
    if isinstance(data, FileReply):
        return json.dumps(
            {
                "status": code,
                "file": {
                    "name": data.name,
                    "type": data.ctype,
                    "inline": data.inline,
                    "data": base64.b64encode(data.data).decode("ascii"),
                },
            }
        )
    return json.dumps({"status": code, "data": data}, default=str)


def erase() -> None:
    """Delete everything offerhound saved in this browser, the API key included."""
    if _api is None:
        raise RuntimeError("start() first")
    app = _api.app
    app.close()
    for child in app.paths.home.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    os.environ.pop(settings.KEY_ENV, None)
    start(str(app.paths.home), app.tasks.on_log)
