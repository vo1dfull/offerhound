"""Local dashboard: stdlib HTTP server + a static single-page app.

Security model (it holds your resume and contact details, so this matters):
* binds to 127.0.0.1 only, never your network
* every API call needs a random per-session token (sent as a header)
* Host header must be localhost/127.0.0.1 (blocks DNS-rebinding attacks)
* POST/PUT must be application/json (blocks cross-site form CSRF)
* file downloads are restricted to the job's own output folder
"""

from __future__ import annotations

import hmac
import json
import mimetypes
import re
import secrets
import threading
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from offerhound import sources
from offerhound.models import ACTIVE_STATUSES, PIPELINE_STATUSES, STATUSES
from offerhound.pipeline import Hunter

STATIC = Path(__file__).parent / "static"
MAX_BODY = 2 * 1024 * 1024

TABS = {
    "matches": ["matched"],
    "shortlist": ["shortlisted", "tailored"],
    "pipeline": list(PIPELINE_STATUSES),
    "filtered": ["filtered", "skipped", "closed"],
    "all": list(STATUSES),
}


class Tasks:
    """Tiny background task runner so long jobs (hunt, tailor, apply) don't block the UI."""

    def __init__(self) -> None:
        self._tasks: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self.busy_jobs: set[str] = set()

    def start(self, kind: str, fn, key: str | None = None) -> str:  # noqa: ANN001
        task_id = uuid.uuid4().hex[:10]
        task = {"id": task_id, "kind": kind, "status": "running", "log": [], "result": None, "error": None}
        with self._lock:
            if key and key in self.busy_jobs:
                raise RuntimeError("already running for this job")
            if key:
                self.busy_jobs.add(key)
            self._tasks[task_id] = task

        def log(msg: str) -> None:
            with self._lock:
                task["log"] = (task["log"] + [str(msg)])[-200:]

        def runner() -> None:
            try:
                task["result"] = fn(log)
                task["status"] = "done"
            except Exception as e:  # surface every failure to the UI, never die silently
                task["status"] = "error"
                task["error"] = str(e) or e.__class__.__name__
                log(traceback.format_exc(limit=3))
            finally:
                if key:
                    with self._lock:
                        self.busy_jobs.discard(key)

        threading.Thread(target=runner, daemon=True, name=f"oh-{kind}").start()
        return task_id

    def get(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            t = self._tasks.get(task_id)
            return dict(t) if t else None


def _public_job(j: dict[str, Any], full: bool = False) -> dict[str, Any]:
    keys = [
        "id",
        "source",
        "company",
        "title",
        "location",
        "remote",
        "url",
        "apply_url",
        "posted_at",
        "employment_type",
        "department",
        "salary",
        "attribution",
        "status",
        "keyword_score",
        "llm_score",
        "score",
        "score_reasons",
        "red_flags",
        "filtered_reason",
        "track",
        "first_seen",
        "applied_at",
        "status_changed",
        "closed_at",
        "notes",
        "duplicate_of",
    ]
    out = {k: j.get(k) for k in keys}
    if full:
        out["description"] = j.get("description", "")
    return out


def make_handler(hunter: Hunter, token: str, port: int, tasks: Tasks):  # noqa: ANN201, C901
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    db, paths = hunter.db, hunter.paths

    class Handler(BaseHTTPRequestHandler):
        server_version = "offerhound"
        sys_version = ""

        def log_message(self, fmt: str, *args: Any) -> None:  # keep the terminal quiet
            return

        # ------------------------------------------------------------ utils
        def _send(self, code: int, body: bytes, ctype: str, extra: dict[str, str] | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                "frame-ancestors 'none'",
            )
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, data: Any, code: int = 200) -> None:
            self._send(code, json.dumps(data, default=str).encode(), "application/json; charset=utf-8")

        def _err(self, code: int, msg: str) -> None:
            self._json({"error": msg}, code)

        def _host_ok(self) -> bool:
            return self.headers.get("Host", "") in allowed_hosts

        def _token_ok(self, query: dict[str, list[str]]) -> bool:
            supplied = self.headers.get("X-OH-Token") or (query.get("t") or [""])[0]
            return bool(supplied) and hmac.compare_digest(supplied, token)

        def _body(self) -> dict[str, Any]:
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                raise ValueError("Content-Type must be application/json")
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ValueError("request too large")
            raw = self.rfile.read(n) if n else b"{}"
            data = json.loads(raw or b"{}")
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object")
            return data

        # ------------------------------------------------------------ verbs
        def do_GET(self) -> None:  # noqa: N802
            self._dispatch("GET")

        def do_HEAD(self) -> None:  # noqa: N802
            self._dispatch("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._dispatch("POST")

        def do_PUT(self) -> None:  # noqa: N802
            self._dispatch("PUT")

        def _dispatch(self, method: str) -> None:
            if not self._host_ok():
                return self._err(403, "bad host")
            url = urlparse(self.path)
            path, query = url.path, parse_qs(url.query)
            try:
                if method == "GET" and not path.startswith(("/api/", "/files/")):
                    return self._static(path)
                if not self._token_ok(query):
                    return self._err(401, "missing or bad token: reopen the link printed in your terminal")
                if path.startswith("/files/"):
                    return self._file(path)
                return self._api(method, path, query)
            except ValueError as e:
                return self._err(400, str(e))
            except KeyError as e:
                return self._err(404, f"not found: {e}")
            except Exception as e:
                traceback.print_exc()
                return self._err(500, str(e))

        def _static(self, path: str) -> None:
            name = "index.html" if path in ("/", "") else path.lstrip("/")
            if not re.fullmatch(r"[a-z0-9_-]+\.(html|js|css|svg|ico|png)", name):
                return self._err(404, "not found")
            f = STATIC / name
            if not f.is_file():
                return self._err(404, "not found")
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            self._send(200, f.read_bytes(), ctype)

        def _file(self, path: str) -> None:
            parts = [unquote(p) for p in path.split("/")[2:]]
            if len(parts) != 2:
                raise KeyError(path)
            job_id, name = parts
            base = paths.job_dir(job_id).resolve()
            target = (base / name).resolve()
            if base not in target.parents or not target.is_file():
                raise KeyError(name)
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            disposition = "inline" if target.suffix in (".html", ".pdf", ".txt", ".json") else "attachment"
            self._send(
                200,
                target.read_bytes(),
                ctype,
                {"Content-Disposition": f'{disposition}; filename="{target.name}"'},
            )

        # -------------------------------------------------------------- api
        def _api(self, method: str, path: str, query: dict[str, list[str]]) -> None:  # noqa: C901
            q = lambda k, d="": (query.get(k) or [d])[0]  # noqa: E731

            if method == "GET" and path == "/api/summary":
                follow = db.follow_ups(hunter.cfg.apply.follow_up_days)
                try:
                    import playwright  # noqa: F401

                    can_apply = True
                except ImportError:
                    can_apply = False
                return self._json(
                    {
                        "stats": db.stats(),
                        "follow_ups": [_public_job(j) for j in follow],
                        "llm": hunter.llm.enabled,
                        "llm_model": hunter.cfg.llm.model if hunter.llm.enabled else "",
                        "can_apply": can_apply,
                        "name": hunter.profile.basics.first_name,
                        "profile_todos": [
                            t for t in hunter.profile.todo_fields() if not t.startswith("answers.")
                        ],
                        "min_score": hunter.cfg.scoring.min_score,
                        "statuses": list(STATUSES),
                        "last_fetch": db.get_meta("last_run", ""),
                    }
                )

            if method == "GET" and path == "/api/jobs":
                tab = q("tab", "matches")
                statuses = TABS.get(tab, TABS["matches"])
                order = "updated" if tab in ("pipeline", "filtered") else "score"
                min_score = int(q("min")) if q("min").isdigit() else None
                rows = db.jobs(
                    statuses=statuses,
                    min_score=min_score,
                    query=q("q") or None,
                    limit=int(q("limit", "300")),
                    order=order,
                )
                return self._json({"jobs": [_public_job(j) for j in rows]})

            m = re.fullmatch(r"/api/job/([0-9a-f]{12})(?:/(\w+))?", path)
            if m:
                job_id, action = m.group(1), m.group(2)
                job = db.get(job_id)
                if not job:
                    raise KeyError(job_id)
                if method == "GET" and not action:
                    arts = db.artifacts(job_id)
                    for a in arts.values():
                        a["file"] = Path(a["path"]).name if a.get("path") else ""
                    return self._json(
                        {
                            "job": _public_job(job, full=True),
                            "events": db.events(job_id),
                            "artifacts": arts,
                            "busy": job_id in tasks.busy_jobs,
                        }
                    )
                if method == "POST" and action == "status":
                    body = self._body()
                    db.set_status(job_id, str(body.get("status", "")), str(body.get("note", ""))[:500])
                    return self._json({"ok": True})
                if method == "POST" and action == "note":
                    note = str(self._body().get("note", "")).strip()[:2000]
                    if note:
                        db.add_note(job_id, note)
                    return self._json({"ok": True})
                if method == "POST" and action == "tailor":
                    cover = bool(self._body().get("cover"))
                    tid = tasks.start(
                        "tailor", lambda log: hunter.tailor_job(job_id, with_cover=cover), key=job_id
                    )
                    return self._json({"task": tid})
                if method == "POST" and action == "apply":
                    self._body()
                    from offerhound.cli import run_copilot

                    tid = tasks.start("apply", lambda log: run_copilot(hunter, job_id, log=log), key=job_id)
                    return self._json({"task": tid})
                if method == "PUT" and action == "answers":
                    answers = self._body().get("answers")
                    if not isinstance(answers, list):
                        raise ValueError("answers must be a list")
                    clean = [
                        {
                            "label": str(a.get("label", ""))[:500],
                            "answer": str(a.get("answer", ""))[:5000],
                            "required": bool(a.get("required")),
                            "type": str(a.get("type", "")),
                            "options": [str(o)[:200] for o in a.get("options") or []][:50],
                            "source": "you" if a.get("edited") else str(a.get("source", "")),
                            "warnings": [] if a.get("edited") else a.get("warnings") or [],
                        }
                        for a in answers
                        if isinstance(a, dict)
                    ]
                    out_dir = paths.job_dir(job_id)
                    out_dir.mkdir(parents=True, exist_ok=True)
                    (out_dir / "answers.json").write_text(
                        json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8"
                    )
                    db.save_artifact(
                        job_id, "answers", path=str(out_dir / "answers.json"), content=json.dumps(clean)
                    )
                    return self._json({"ok": True})
                raise KeyError(path)

            if method == "POST" and path == "/api/run":
                force = bool(self._body().get("force"))

                def do_run(log):  # noqa: ANN001, ANN202
                    hunter.log = log
                    rep = hunter.run(force=force)
                    from offerhound.db import now_iso

                    db.set_meta("last_run", now_iso())
                    return rep.to_dict()

                return self._json({"task": tasks.start("run", do_run, key="__run__")})

            if method == "POST" and path == "/api/add":
                body = self._body()
                url = str(body.get("url", "")).strip()
                if url and not url.startswith(("http://", "https://")):
                    raise ValueError("URL must start with http:// or https://")
                if body.get("description"):
                    job = sources.manual_job(
                        str(body.get("title", "")),
                        str(body.get("company", "")),
                        str(body["description"])[:60000],
                        url,
                        str(body.get("location", "")),
                    )
                elif url:
                    job = sources.import_url(url)
                else:
                    raise ValueError("give a URL or paste the job description")
                return self._json({"id": hunter.add_job(job)})

            m = re.fullmatch(r"/api/task/([0-9a-f]{10})", path)
            if method == "GET" and m:
                t = tasks.get(m.group(1))
                if not t:
                    raise KeyError("task")
                return self._json(t)

            raise KeyError(path)

    return Handler


def serve(hunter: Hunter, port: int = 8765, open_browser: bool = True) -> None:
    token = secrets.token_urlsafe(24)
    tasks = Tasks()
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(hunter, token, port, tasks))
    except OSError:
        raise SystemExit(f"Port {port} is busy. Try: offerhound dashboard --port {port + 1}") from None
    url = f"http://127.0.0.1:{port}/#t={token}"
    print(
        f"\n  offerhound dashboard running at:\n\n    {url}\n\n  (only reachable from this computer; Ctrl+C to stop)\n",
        flush=True,
    )
    if open_browser:
        import webbrowser

        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n  bye. good hunting.")
    finally:
        httpd.server_close()


# Used by tests to run the server on an ephemeral port.
def start_background(hunter: Hunter, port: int = 0) -> tuple[ThreadingHTTPServer, str, int]:
    token = secrets.token_urlsafe(24)
    tasks = Tasks()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), lambda *a: None)  # type: ignore[arg-type]
    real_port = httpd.server_address[1]
    httpd.RequestHandlerClass = make_handler(hunter, token, real_port, tasks)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, token, real_port


__all__ = ["serve", "start_background", "ACTIVE_STATUSES"]
