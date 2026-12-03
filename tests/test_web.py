"""The browser version's Python side, run here in plain Python.

In the browser the same calls come from web/worker.js through Pyodide; what
can't run outside a browser (XMLHttpRequest) is faked.
"""

import base64
import io
import json
import os
import sys
import threading
import time
import types
import zipfile

import pytest

from offerhound import http, llm, resume_import, settings, sources
from offerhound.dashboard import web

RESUME = b"""# Sam Rivera

sam@example.com | Toronto, Canada

## Experience

### Data Analyst, Northwind Logistics
Jun 2023 - Present

- Built a Power BI dashboard used by 40 dispatchers

## Skills

Python, SQL, Power BI
"""
KEY = "test-key-abcdefghijklmnop1234"


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


@pytest.fixture
def browser(tmp_path, monkeypatch):
    monkeypatch.setenv(settings.KEY_ENV, "")
    home = tmp_path / "home"
    logged = []
    web.start(str(home), lambda kind, line: logged.append((kind, line)))

    def call(method, path, body=None):
        route, _, query = path.partition("?")
        return json.loads(web.call(method, route, query, "" if body is None else json.dumps(body)))

    def wait(task):
        for _ in range(200):
            t = call("GET", f"/api/task/{task}")["data"]
            if t["status"] != "running":
                return t
            time.sleep(0.05)
        raise AssertionError("task never finished")

    call.wait = wait
    yield call, home, logged
    if web._api.app.hunter is not None:
        web._api.app.hunter.db.close()


def set_up(call):
    choices = {"roles": ["data"], "level": "entry", "region": "canada", "cities": ["Toronto"]}
    assert call("POST", "/api/setup", {"choices": choices})["status"] == 200
    task = call("POST", "/api/resume", {"name": "cv.md", "data": b64(RESUME)})["data"]["task"]
    assert call.wait(task)["status"] == "done"


def test_same_routes_without_a_server(browser):
    call, home, _ = browser
    r = call("GET", "/api/state")
    assert r["status"] == 200 and not r["data"]["ready"]
    assert call("GET", "/api/jobs")["status"] == 409  # setup first

    set_up(call)
    assert call("GET", "/api/state")["data"]["ready"]
    job = call(
        "POST",
        "/api/add",
        {"title": "Data Analyst", "company": "Example Freight", "description": "SQL and Power BI"},
    )["data"]["id"]
    assert call("GET", f"/api/job/{job}")["data"]["job"]["company"] == "Example Freight"

    assert call("GET", "/api/nope")["status"] == 404
    assert call("POST", "/api/add", ["not", "an", "object"])["status"] == 400
    assert call("POST", "/api/add", {"description": "y" * (3 * 1024 * 1024)})["status"] == 400


def test_job_files_come_back_as_base64_and_stay_in_their_folder(browser):
    call, home, _ = browser
    folder = home / "output" / "abc123def456"
    folder.mkdir(parents=True)
    (folder / "answers.json").write_text('{"a": 1}', encoding="utf-8")
    (home / "offerhound.toml").write_text("secret = 1\n", encoding="utf-8")

    r = call("GET", "/files/abc123def456/answers.json")
    assert r["status"] == 200 and r["file"]["inline"]
    assert base64.b64decode(r["file"]["data"]) == b'{"a": 1}'
    assert call("GET", "/files/abc123def456/..%2F..%2Fofferhound.toml")["status"] == 404


def test_a_site_that_cant_be_read_is_an_error_not_a_crash(browser, monkeypatch):
    call, _, _ = browser
    set_up(call)

    def refuse(url):
        raise http.HttpError(url, None, "the browser couldn't read it")

    monkeypatch.setattr(sources, "import_url", refuse)
    r = call("POST", "/api/add", {"url": "https://jobs.example.com/1"})
    assert r["status"] == 502 and "couldn't read it" in r["data"]["error"]


def test_backup_restore_and_erase(browser):
    call, home, _ = browser
    set_up(call)
    assert call("PUT", "/api/settings/ai", {"provider": "groq", "api_key": KEY})["status"] == 200
    job = call("POST", "/api/add", {"title": "Analyst", "company": "Example Co", "description": "SQL"})[
        "data"
    ]["id"]
    call("POST", f"/api/job/{job}/note", {"note": "talked to the recruiter"})

    r = call("GET", "/api/backup")["data"]
    assert r["name"].startswith("offerhound-backup-") and r["name"].endswith(".zip")
    raw = base64.b64decode(r["data"])
    z = zipfile.ZipFile(io.BytesIO(raw))
    names = set(z.namelist())
    assert {"offerhound.toml", "profile.toml", "data/offerhound.db"} <= names
    assert ".env" not in names
    assert not any(KEY.encode() in z.read(n) for n in names)  # the key never leaves

    web.erase()
    assert not call("GET", "/api/state")["data"]["has_config"]
    assert list(home.iterdir()) == []
    assert not os.environ.get(settings.KEY_ENV)

    r = call("POST", "/api/restore", {"data": r["data"]})
    assert r["status"] == 200 and r["data"]["state"]["ready"]
    assert "talked to the recruiter" in call("GET", f"/api/job/{job}")["data"]["job"]["notes"]


def test_shared_ai_setting_and_the_resume_stays_in_the_browser(browser, monkeypatch):
    call, home, _ = browser
    choices = {"roles": ["data"], "level": "entry", "region": "canada", "cities": ["Toronto"]}
    assert call("POST", "/api/setup", {"choices": choices})["status"] == 200
    assert call("PUT", "/api/settings/ai", {"provider": "shared"})["status"] == 400  # not a browser

    monkeypatch.setattr(llm, "SHARED_AI_URL", "https://offerhound-ai.example.workers.dev/v1")
    monkeypatch.setattr(http, "IN_BROWSER", True)
    r = call("PUT", "/api/settings/ai", {"provider": "shared", "model": "something-else"})
    assert r["status"] == 200
    assert r["data"]["ai"]["provider"] == "shared" and r["data"]["ai"]["model"] == "gemini-shared"

    # a resume has an email and phone number in it: it isn't sent to Google's free tier
    monkeypatch.setattr(resume_import, "with_llm", lambda *a: pytest.fail("resume went to the shared AI"))
    task = call("POST", "/api/resume", {"name": "cv.md", "data": b64(RESUME)})["data"]["task"]
    assert call.wait(task)["status"] == "done"
    assert call("GET", "/api/state")["data"]["ready"]


def zip_of(files: dict) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return b64(buf.getvalue())


@pytest.mark.parametrize(
    "data",
    [
        b64(b"not a zip at all"),
        zip_of({"profile.toml": "x"}),  # no offerhound.toml: not a backup
        zip_of({"offerhound.toml": "x", "../escape.txt": "x"}),
        zip_of({"offerhound.toml": "x", ".env": "OFFERHOUND_API_KEY=someone-elses"}),
    ],
)
def test_restore_refuses_anything_that_isnt_a_clean_backup(browser, data):
    call, home, _ = browser
    r = call("POST", "/api/restore", {"data": data})
    assert r["status"] == 400
    assert not (home.parent / "escape.txt").exists() and not (home / ".env").exists()


# ------------------------------------------------------- browser-only code


class FakeBuffer:
    def __init__(self, data):
        self.data = data

    def to_bytes(self):
        return self.data


class FakeXHR:
    made = []

    def __init__(self):
        self.headers, self.status, self.response = {}, 0, None
        FakeXHR.made.append(self)

    @classmethod
    def new(cls):
        return cls()

    def open(self, method, url, is_async):
        self.method, self.url, self.is_async = method, url, is_async

    def setRequestHeader(self, k, v):  # noqa: N802 (the browser's name)
        self.headers[k] = v

    def send(self, body):
        if "blocked" in self.url:
            raise RuntimeError("NetworkError: CORS")
        self.status, self.response = (
            (404, None) if "missing" in self.url else (200, FakeBuffer(b'{"ok": true}'))
        )

    def getResponseHeader(self, name):  # noqa: N802
        return None


@pytest.fixture
def in_browser(monkeypatch):
    FakeXHR.made = []
    monkeypatch.setitem(sys.modules, "js", types.SimpleNamespace(XMLHttpRequest=FakeXHR))
    monkeypatch.setitem(sys.modules, "pyodide", types.ModuleType("pyodide"))
    monkeypatch.setitem(sys.modules, "pyodide.ffi", types.SimpleNamespace(to_js=lambda b: b))
    monkeypatch.setattr(http, "IN_BROWSER", True)
    monkeypatch.setattr(http, "MIN_INTERVAL_PER_HOST", 0)


def test_requests_go_through_the_browser(in_browser):
    assert http.get_json("https://boards.example.com/jobs") == {"ok": True}
    xhr = FakeXHR.made[-1]
    assert xhr.is_async is False  # fine in a worker, and the Python code stays as it is
    assert "User-Agent" not in xhr.headers and "Accept-Encoding" not in xhr.headers  # the browser's own
    assert xhr.headers["Accept"].startswith("application/json")

    with pytest.raises(http.NotFound):
        http.get_json("https://boards.example.com/missing")

    FakeXHR.made = []
    with pytest.raises(http.HttpError, match="couldn't read it"):
        http.get_text("https://blocked.example.com/job/1")
    assert len(FakeXHR.made) == 1  # a refusal won't change on retry, so there's none


def test_each_runs_one_at_a_time_in_the_browser(in_browser):
    seen = []
    out = list(http.each(lambda x: seen.append(threading.get_ident()) or x * 2, range(5)))
    assert out == [0, 2, 4, 6, 8]
    assert set(seen) == {threading.get_ident()}


def test_each_keeps_order_with_threads():
    assert list(http.each(lambda x: x * x, range(20))) == [x * x for x in range(20)]
