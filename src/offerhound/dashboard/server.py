"""Local app server: stdlib HTTP server + a static single-page app.

Security model (it holds your resume, contact details and API key, so this matters):
* binds to 127.0.0.1 only, never your network
* every API call needs a random per-session token (sent as a header)
* Host header must be localhost/127.0.0.1 (blocks DNS-rebinding attacks)
* POST/PUT must be application/json (blocks cross-site form CSRF)
* file downloads are restricted to the job's own output folder
* the API key can be set from the app but is never sent back to it

The routes live in ``Api`` so the browser version (``web.py``) can call them
without a server.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import io
import json
import re
import secrets
import sys
import threading
import traceback
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from offerhound import __version__, presets, settings, sources
from offerhound.config import ConfigError, Paths, load_config, load_env, load_profile
from offerhound.db import DB, now_iso
from offerhound.http import HttpError
from offerhound.llm import LLM, LLMError
from offerhound.models import ACTIVE_STATUSES, PIPELINE_STATUSES, STATUSES
from offerhound.pipeline import Hunter
from offerhound.scoring import profile_fingerprint

STATIC = Path(__file__).parent / "static"
MAX_BODY = 2 * 1024 * 1024
MAX_UPLOAD = 16 * 1024 * 1024  # a resume, base64-encoded
MAX_RESTORE = 96 * 1024 * 1024  # a backup zip, base64-encoded
RESUME_TYPES = (".pdf", ".docx", ".txt", ".md", ".markdown", ".json")
# never in a backup: the API key, the desktop window's browser profile, upload leftovers
BACKUP_SKIP = (".env", "app-window", "app.lock", "browser-profile")
CTYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}

TABS = {
    "matches": ["matched"],
    "shortlist": ["shortlisted", "tailored"],
    "pipeline": list(PIPELINE_STATUSES),
    "filtered": ["filtered", "skipped", "closed"],
    "all": list(STATUSES),
}
INSIGHT_STATUSES = ["matched", "shortlisted", "tailored", "applied", "interviewing", "offer"]
# Python in the browser (Pyodide) has no threads: tasks run inline there.
CAN_THREAD = sys.platform != "emscripten"


class NotReady(Exception):
    """The API call needs a finished setup."""


class Tasks:
    """Tiny background task runner so long jobs (hunt, tailor, apply) don't block the UI."""

    def __init__(self) -> None:
        self._tasks: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self.busy_jobs: set[str] = set()
        # called with (task kind, line) as a task logs; the browser version streams these
        self.on_log: Callable[[str, str], None] | None = None

    def start(self, kind: str, fn: Callable[[Callable[[str], None]], Any], key: str | None = None) -> str:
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
            if self.on_log:
                self.on_log(kind, str(msg))

        def runner() -> None:
            try:
                task["result"] = fn(log)
                task["status"] = "done"
            except Exception as e:  # surface every failure to the UI, never die silently
                task["status"] = "error"
                task["error"] = str(e) or e.__class__.__name__
                if not isinstance(e, (LLMError, ValueError, ConfigError)):
                    log(traceback.format_exc(limit=3))
            finally:
                if key:
                    with self._lock:
                        self.busy_jobs.discard(key)

        if CAN_THREAD:
            threading.Thread(target=runner, daemon=True, name=f"oh-{kind}").start()
        else:
            runner()
        return task_id

    def get(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            t = self._tasks.get(task_id)
            return dict(t) if t else None


class App:
    """What the server works with. ``hunter`` stays None until setup is finished."""

    def __init__(self, paths: Paths, hunter: Hunter | None = None) -> None:
        self.paths = paths
        self.hunter = hunter
        self.error = ""
        self.tasks = Tasks()
        self.stop: Callable[[], None] = lambda: None
        self._lock = threading.Lock()
        if hunter is None:
            self.reload()

    def reload(self) -> None:
        """Re-read the files after the app (or you, in an editor) changed them."""
        with self._lock:
            load_env(self.paths.env)
            if not (self.paths.config.exists() and self.paths.profile.exists()):
                return
            try:
                cfg = load_config(self.paths.config)
                profile = load_profile(self.paths.profile)
            except ConfigError as e:
                self.error = str(e)
                return
            self.error = ""
            if self.hunter is None:
                self.hunter = Hunter(self.paths, cfg, profile, DB(self.paths.db), log=lambda m: None)
            else:
                self.hunter.cfg, self.hunter.profile, self.hunter.llm = cfg, profile, LLM(cfg.llm)

    def close(self) -> None:
        """Let go of the database (before a restore replaces it)."""
        with self._lock:
            if self.hunter is not None:
                self.hunter.db.close()
                self.hunter = None

    def need(self) -> Hunter:
        if self.hunter is None:
            raise NotReady(self.error or "finish setting up first")
        return self.hunter

    def state(self) -> dict[str, Any]:
        p = self.paths
        example = False
        if self.hunter is not None:
            example = self.hunter.profile.basics.first_name.strip().upper() == "TODO"
        return {
            "ready": self.hunter is not None,
            "has_config": p.config.exists(),
            "has_profile": p.profile.exists(),
            "profile_is_example": example,
            "choices_saved": settings.load_choices(p) is not None,
            "error": self.error,
            "home": str(p.home),
            "version": __version__,
        }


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


def _options() -> dict[str, Any]:
    from offerhound.cli import _guess_region

    return {
        "roles": [{"key": k, "name": r.name} for k, r in presets.ROLES.items()],
        "levels": [{"key": k, "name": lv.name} for k, lv in presets.LEVELS.items()],
        "regions": [
            {"key": k, "name": r.name, "examples": presets.city_examples(r)}
            for k, r in presets.REGIONS.items()
        ],
        "industries": [{"key": k, "name": i.name} for k, i in presets.INDUSTRIES.items()],
        "providers": [
            {
                "key": k,
                "name": p["name"],
                "model": p["model"],
                "key_url": p["key_url"],
                "no_key": bool(p.get("no_key")),
                "shared": bool(p.get("shared")),
            }
            for k, p in settings.PROVIDERS.items()
            if not p.get("shared") or settings.shared_ai_available()
        ],
        "region_guess": _guess_region(),
    }


@dataclass
class FileReply:
    """A file from a job's output folder, for /files/<job>/<name>."""

    data: bytes
    name: str
    ctype: str
    inline: bool


Body = Callable[..., dict[str, Any]]  # body(limit=MAX_BODY) -> the request's JSON object


class Api:
    """Every route the app uses. ``respond`` turns errors into status codes."""

    def __init__(self, app: App) -> None:
        self.app = app

    def respond(self, method: str, path: str, query: dict[str, list[str]], body: Body) -> tuple[int, Any]:
        try:
            if path.startswith("/files/"):
                return 200, self.file(path)
            return 200, self.route(method, path, query, body)
        except NotReady as e:
            return 409, {"error": str(e), "setup": True}
        except (ValueError, ConfigError) as e:
            return 400, {"error": str(e)}
        except KeyError as e:
            return 404, {"error": f"not found: {e}"}
        except HttpError as e:  # a site that's down or won't be read: say so, it's not a bug
            return 502, {"error": str(e)}
        except Exception as e:
            traceback.print_exc()
            return 500, {"error": str(e)}

    def file(self, path: str) -> FileReply:
        parts = [unquote(p) for p in path.split("/")[2:]]
        if len(parts) != 2:
            raise KeyError(path)
        job_id, name = parts
        base = self.app.paths.job_dir(job_id).resolve()
        target = (base / name).resolve()
        if base not in target.parents or not target.is_file():
            raise KeyError(name)
        return FileReply(
            target.read_bytes(),
            target.name,
            CTYPES.get(target.suffix, "application/octet-stream"),
            target.suffix in (".html", ".pdf", ".txt", ".json"),
        )

    # ------------------------------------------------------------------ api
    def route(self, method: str, path: str, query: dict[str, list[str]], body: Body) -> Any:
        app, tasks = self.app, self.app.tasks
        q = lambda k, d="": (query.get(k) or [d])[0]  # noqa: E731
        route = (method, path)

        if route == ("GET", "/api/state"):
            return app.state()
        if route == ("GET", "/api/options"):
            return _options()
        if route == ("POST", "/api/quit"):
            threading.Timer(0.3, app.stop).start()
            return {"ok": True}
        if path.startswith(("/api/setup", "/api/settings", "/api/profile", "/api/resume")):
            return self.setup(method, path, body)
        if route == ("GET", "/api/backup"):
            return self.backup()
        if route == ("POST", "/api/restore"):
            return self.restore(body(MAX_RESTORE))
        m = re.fullmatch(r"/api/task/([0-9a-f]{10})", path)
        if method == "GET" and m:
            t = tasks.get(m.group(1))
            if not t:
                raise KeyError("task")
            return t

        h = app.need()
        db = h.db
        if route == ("GET", "/api/summary"):
            follow = db.follow_ups(h.cfg.apply.follow_up_days)
            try:
                import playwright  # noqa: F401

                can_apply = True
            except ImportError:
                can_apply = False
            return {
                "stats": db.stats(),
                "follow_ups": [_public_job(j) for j in follow],
                "llm": h.llm.enabled,
                "llm_model": h.cfg.llm.model if h.llm.enabled else "",
                "can_apply": can_apply,
                "name": h.profile.basics.first_name,
                "profile_todos": [t for t in h.profile.todo_fields() if not t.startswith("answers.")],
                "min_score": h.cfg.scoring.min_score,
                "statuses": list(STATUSES),
                "last_fetch": db.get_meta("last_run", ""),
                "profile_version": profile_fingerprint(h.profile),
            }

        if route == ("GET", "/api/jobs"):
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
            return {"jobs": [_public_job(j) for j in rows]}

        if route == ("GET", "/api/insights"):
            from offerhound.insights import skill_gaps

            rows = db.jobs(statuses=INSIGHT_STATUSES, limit=500, order="score")
            return skill_gaps(rows, h.cfg, h.profile)

        m = re.fullmatch(r"/api/job/([0-9a-f]{12})(?:/(\w+))?", path)
        if m:
            return self.job(h, method, m.group(1), m.group(2), body)

        if route == ("POST", "/api/run"):
            force = bool(body().get("force"))

            def do_run(log):  # noqa: ANN001, ANN202
                h.log = log
                rep = h.run(force=force)
                db.set_meta("last_run", now_iso())
                return rep.to_dict()

            return {"task": tasks.start("run", do_run, key="__run__")}

        if route == ("POST", "/api/add"):
            b = body()
            url = str(b.get("url", "")).strip()
            if url and not url.startswith(("http://", "https://")):
                raise ValueError("URL must start with http:// or https://")
            if b.get("description"):
                job = sources.manual_job(
                    str(b.get("title", "")),
                    str(b.get("company", "")),
                    str(b["description"])[:60000],
                    url,
                    str(b.get("location", "")),
                )
            elif url:
                job = sources.import_url(url)
            else:
                raise ValueError("give a URL or paste the job description")
            return {"id": h.add_job(job)}

        raise KeyError(path)

    # ----------------------------------------------------------------- jobs
    def job(self, h: Hunter, method: str, job_id: str, action: str | None, body: Body) -> Any:  # noqa: C901
        db, tasks = h.db, self.app.tasks
        job = db.get(job_id)
        if not job:
            raise KeyError(job_id)
        if method == "GET" and not action:
            arts = db.artifacts(job_id)
            for a in arts.values():
                a["file"] = Path(a["path"]).name if a.get("path") else ""
            return {
                "job": _public_job(job, full=True),
                "events": db.events(job_id),
                "artifacts": arts,
                "busy": job_id in tasks.busy_jobs,
            }
        if method == "POST" and action == "status":
            b = body()
            db.set_status(job_id, str(b.get("status", "")), str(b.get("note", ""))[:500])
            return {"ok": True}
        if method == "POST" and action == "note":
            note = str(body().get("note", "")).strip()[:2000]
            if note:
                db.add_note(job_id, note)
            return {"ok": True}
        if method == "POST" and action == "tailor":
            cover = bool(body().get("cover"))
            return {
                "task": tasks.start("tailor", lambda log: h.tailor_job(job_id, with_cover=cover), key=job_id)
            }
        if method == "POST" and action == "fit":
            body()
            if not h.llm.enabled:
                raise ValueError("Turn on AI in Settings to run a fit check.")
            from offerhound import fit

            def do_fit(log):  # noqa: ANN001, ANN202
                result = fit.check(job, h.profile, h.llm)
                result.profile_version = profile_fingerprint(h.profile)
                out = result.to_dict()
                db.save_artifact(job_id, "fit", content=json.dumps(out))
                db.event(job_id, "fit", result.summary[:300])
                return out

            return {"task": tasks.start("fit", do_fit, key=job_id)}
        if method == "POST" and action == "apply":
            body()
            from offerhound.cli import run_copilot

            return {"task": tasks.start("apply", lambda log: run_copilot(h, job_id, log=log), key=job_id)}
        if method == "PUT" and action == "answers":
            answers = body().get("answers")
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
            out_dir = self.app.paths.job_dir(job_id)
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "answers.json").write_text(
                json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            db.save_artifact(job_id, "answers", path=str(out_dir / "answers.json"), content=json.dumps(clean))
            return {"ok": True}
        raise KeyError(action or job_id)

    # ---------------------------------------------------- setup & settings
    def setup(self, method: str, path: str, body: Body) -> Any:  # noqa: C901
        app, paths = self.app, self.app.paths
        route = (method, path)
        if route == ("POST", "/api/setup"):
            choices = settings.choices_from(body().get("choices") or {})
            settings.ensure_home(paths)
            settings.save_choices(paths, choices)
            app.reload()
            return app.state()

        if route == ("GET", "/api/settings"):
            choices = settings.load_choices(paths)
            if choices is None:
                from offerhound.cli import _guess_region

                choices = presets.Choices(region=_guess_region())
            llm = None
            if paths.config.exists():
                try:
                    llm = load_config(paths.config).llm
                except ConfigError:
                    llm = None
            return {
                "choices": asdict(choices),
                "ai": settings.ai_view(llm) if llm else {"provider": "none", "model": "", "has_key": False},
                "home": str(paths.home),
            }
        if route == ("PUT", "/api/settings/hunt"):
            settings.save_choices(paths, settings.choices_from(body().get("choices") or {}))
            app.reload()
            return {"ok": True}
        if route == ("PUT", "/api/settings/ai"):
            if not paths.config.exists():
                raise ValueError("pick what you're looking for first")
            b = body()
            key = b.get("api_key")
            settings.save_ai(
                paths,
                str(b.get("provider") or ""),
                str(b.get("model") or ""),
                str(b.get("base_url") or ""),
                None if key is None else str(key)[:500],
            )
            app.reload()
            return {"ok": True, "ai": settings.ai_view(load_config(paths.config).llm)}
        if route == ("POST", "/api/settings/ai/test"):
            body()
            llm = LLM(load_config(paths.config).llm)
            if not llm.configured:
                return {"ok": False, "error": "AI is turned off."}
            if not llm.is_local:
                llm.cfg.timeout_seconds = min(llm.cfg.timeout_seconds, 30)  # someone is watching this one
            try:
                reply = llm.complete("You are a connection test.", "Reply with just the word: ready", 400)
            except LLMError as e:
                return {"ok": False, "error": str(e)}
            return {
                "ok": True,
                "reply": reply.strip()[:80],
                "model": "Gemini" if llm.is_shared else llm.cfg.model,
            }

        if route == ("GET", "/api/profile"):
            if not paths.profile.exists():
                raise KeyError("profile")
            prof = load_profile(paths.profile)
            return {"profile": asdict(prof), "todos": prof.todo_fields()}
        if route == ("PUT", "/api/profile"):
            prof = settings.profile_from(body().get("profile") or {})
            settings.save_profile(paths, prof)
            app.reload()
            return {"ok": True, "todos": prof.todo_fields()}

        if route == ("POST", "/api/resume"):
            b = body(MAX_UPLOAD)
            name = Path(str(b.get("name") or "resume.pdf")).name
            if not name.lower().endswith(RESUME_TYPES):
                raise ValueError("use a PDF, DOCX, TXT, Markdown or JSON Resume file")
            data = _b64(b.get("data"), "couldn't read the uploaded file")
            if not data:
                raise ValueError("the file is empty")
            ai = b.get("ai") is True
            return {
                "task": app.tasks.start("resume", lambda log: _import(app, name, data, ai), key="__resume__")
            }

        raise KeyError(path)

    # ------------------------------------------------------ backup/restore
    def backup(self) -> dict[str, Any]:
        """Everything in the offerhound folder as a zip, except the API key."""
        paths = self.app.paths
        home = paths.home
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            if paths.db.exists():
                snap = home / f".backup-{secrets.token_hex(4)}.db"
                try:
                    if self.app.hunter:
                        self.app.hunter.db.snapshot(snap)
                    else:
                        db = DB(paths.db)
                        db.snapshot(snap)
                        db.close()
                    z.write(snap, paths.db.relative_to(home).as_posix())
                finally:
                    snap.unlink(missing_ok=True)
            for f in sorted(home.rglob("*")):
                rel = f.relative_to(home)
                if (
                    not f.is_file()
                    or any(part in BACKUP_SKIP for part in rel.parts)
                    or rel.name.startswith((".upload-", ".backup-", ".profile-new"))
                    or (f.parent == paths.db.parent and f.name.startswith(paths.db.name))
                ):
                    continue
                z.write(f, rel.as_posix())
        return {
            "name": f"offerhound-backup-{date.today().isoformat()}.zip",
            "data": base64.b64encode(buf.getvalue()).decode("ascii"),
        }

    def restore(self, b: dict[str, Any]) -> dict[str, Any]:
        """Put a backup zip back. Files in it replace the current ones."""
        raw = _b64(b.get("data"), "couldn't read that file")
        try:
            z = zipfile.ZipFile(io.BytesIO(raw))
        except zipfile.BadZipFile:
            raise ValueError(
                "That file isn't a zip. Pick the offerhound-backup file you downloaded."
            ) from None
        with z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            names = {i.filename for i in infos}
            if "offerhound.toml" not in names:
                raise ValueError("That zip isn't an offerhound backup (there's no offerhound.toml in it).")
            if sum(i.file_size for i in infos) > 512 * 1024 * 1024:
                raise ValueError("That backup is too large to restore here.")
            for i in infos:
                p = PurePosixPath(i.filename)
                if (
                    p.is_absolute()
                    or ".." in p.parts
                    or "\\" in i.filename
                    or any(x in BACKUP_SKIP for x in p.parts)
                ):
                    raise ValueError(f"The backup has a file it shouldn't: {i.filename}")
            home = self.app.paths.home
            self.app.close()
            for leftover in ("-wal", "-shm", "-journal"):
                Path(str(self.app.paths.db) + leftover).unlink(missing_ok=True)
            for i in infos:
                dest = home.joinpath(*PurePosixPath(i.filename).parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(i))
        self.app.reload()
        return {"ok": True, "files": len(infos), "state": self.app.state()}


def _b64(value: Any, problem: str) -> bytes:
    try:
        return base64.b64decode(str(value or ""), validate=True)
    except (binascii.Error, ValueError):
        raise ValueError(problem) from None


def make_handler(app: App, token: str, port: int):  # noqa: ANN201
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    api = Api(app)

    class Handler(BaseHTTPRequestHandler):
        server_version = "offerhound"
        sys_version = ""

        def log_message(self, fmt: str, *args: Any) -> None:  # keep the terminal quiet
            return

        # ------------------------------------------------------------ utils
        def _send(self, code: int, body: bytes, ctype: str, extra: dict[str, str] | None = None) -> None:
            self._drain()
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

        def _err(self, code: int, msg: str, **extra: Any) -> None:
            self._json({"error": msg, **extra}, code)

        def _host_ok(self) -> bool:
            return self.headers.get("Host", "") in allowed_hosts

        def _token_ok(self, query: dict[str, list[str]]) -> bool:
            supplied = self.headers.get("X-OH-Token") or (query.get("t") or [""])[0]
            return bool(supplied) and hmac.compare_digest(supplied, token)

        def _body(self, limit: int = MAX_BODY) -> dict[str, Any]:
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                raise ValueError("Content-Type must be application/json")
            n = int(self.headers.get("Content-Length") or 0)
            if n > limit:
                raise ValueError("request too large")
            self._unread = False
            raw = self.rfile.read(n) if n else b"{}"
            data = json.loads(raw or b"{}")
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object")
            return data

        def _drain(self) -> None:
            # Answering before the body is read (an error, a refusal) makes Windows reset the
            # connection, and the page gets a network error instead of the message.
            if not getattr(self, "_unread", False):
                return
            self._unread = False
            n = int(self.headers.get("Content-Length") or 0)
            if 0 < n <= MAX_BODY:
                self.rfile.read(n)
            elif n:
                self.close_connection = True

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
            self._unread = True
            if not self._host_ok():
                return self._err(403, "bad host")
            url = urlparse(self.path)
            path, query = url.path, parse_qs(url.query)
            if method == "GET" and not path.startswith(("/api/", "/files/")):
                return self._static(path)
            if not self._token_ok(query):
                return self._err(401, "missing or bad token: reopen offerhound")
            code, data = api.respond(method, path, query, self._body)
            if isinstance(data, FileReply):
                disposition = "inline" if data.inline else "attachment"
                return self._send(
                    code,
                    data.data,
                    data.ctype,
                    {"Content-Disposition": f'{disposition}; filename="{data.name}"'},
                )
            return self._json(data, code)

        def _static(self, path: str) -> None:
            name = "index.html" if path in ("/", "") else path.lstrip("/")
            if not re.fullmatch(r"[a-z0-9_-]+\.(html|js|css|svg|ico|png)", name):
                return self._err(404, "not found")
            f = STATIC / name
            if not f.is_file():
                return self._err(404, "not found")
            self._send(200, f.read_bytes(), CTYPES.get(f.suffix, "application/octet-stream"))

    return Handler


def _import(app: App, name: str, data: bytes, ai: bool = False) -> dict[str, Any]:
    """Build the profile from a resume. Instant and local unless `ai` is set; if the AI
    can't do it, the profile stays as it was."""
    from offerhound import resume_import

    paths = app.paths
    paths.home.mkdir(parents=True, exist_ok=True)
    tmp = paths.home / f".upload-{secrets.token_hex(4)}{Path(name).suffix.lower()}"
    tmp.write_bytes(data)
    try:
        llm = None
        if paths.config.exists():
            try:
                llm = LLM(load_config(paths.config).llm)
            except ConfigError:
                llm = None
        # the shared AI is Google's free tier: a resume (with your email and phone) isn't sent there
        can_ai = llm is not None and llm.enabled and not llm.is_shared and not name.lower().endswith(".json")
        if ai and not can_ai:
            raise ValueError("Turn on AI in Settings first.")
        if ai:
            try:
                imp = resume_import.with_llm(resume_import.extract_text(tmp), llm)
            except LLMError as e:
                raise ValueError(f"{e} The first reading is still there.") from None
            except (resume_import.ImportFailed, ValueError):
                raise ValueError("The AI's answer couldn't be used, so the first reading stays.") from None
        else:
            imp = resume_import.import_resume(tmp)
        resume_import.write_profile(imp, paths.profile, name)
    except resume_import.ImportFailed as e:
        raise ValueError(str(e)) from None
    finally:
        tmp.unlink(missing_ok=True)
    app.reload()
    d = imp.data
    return {
        "used_llm": imp.used_llm,
        "can_ai": can_ai,
        "notes": imp.notes,
        "roles": len(d["experience"]),
        "projects": len(d["projects"]),
        "bullets": sum(len(e["bullets"]) for e in d["experience"])
        + sum(len(p["bullets"]) for p in d["projects"]),
        "skills": sum(len(v) for v in d["skills"].values()),
    }


def make_server(app: App, port: int = 0) -> tuple[ThreadingHTTPServer, str, int]:
    """Bind the server (port 0 picks a free one). Returns (server, token, port)."""
    token = secrets.token_urlsafe(24)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), lambda *a: None)  # type: ignore[arg-type]
    real_port = httpd.server_address[1]
    httpd.RequestHandlerClass = make_handler(app, token, real_port)
    app.stop = lambda: threading.Thread(target=httpd.shutdown, daemon=True).start()
    return httpd, token, real_port


def serve(app: App | Hunter, port: int = 8765, open_browser: bool = True) -> None:
    if isinstance(app, Hunter):
        app = App(app.paths, app)
    try:
        httpd, token, port = make_server(app, port)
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
def start_background(hunter: Hunter | App, port: int = 0) -> tuple[ThreadingHTTPServer, str, int]:
    app = hunter if isinstance(hunter, App) else App(hunter.paths, hunter)
    httpd, token, real_port = make_server(app, port)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, token, real_port


__all__ = ["App", "Api", "serve", "start_background", "make_server", "ACTIVE_STATUSES"]
