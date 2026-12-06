"""The desktop app's first run: an empty folder, set up entirely through the API the window uses."""

import base64
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from offerhound import app as desktop
from offerhound import settings
from offerhound.config import Paths, load_profile
from offerhound.dashboard.server import App, start_background
from offerhound.llm import LLM, LLMError

RESUME = b"""# Sam Rivera

sam@example.com | Toronto, Canada

## Experience

### Data Analyst, Northwind Logistics
Jun 2023 - Present

- Built a Power BI dashboard used by 40 dispatchers
- Wrote SQL views over the shipments database

## Skills

Python, SQL, Power BI
"""


class Client:
    def __init__(self, port, token):
        self.port, self.token = port, token

    def __call__(self, method, path, body=None):
        headers = {"X-OH-Token": self.token}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        r = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def wait(self, task):
        for _ in range(100):
            _, t = self("GET", f"/api/task/{task}")
            if t["status"] != "running":
                return t
            time.sleep(0.05)
        raise AssertionError("task never finished")


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv(settings.KEY_ENV, "")  # whatever the tests save is removed afterwards
    paths = Paths(tmp_path / "home")
    a = App(paths)
    httpd, token, port = start_background(a)
    yield paths, a, Client(port, token)
    httpd.shutdown()
    httpd.server_close()
    if a.hunter is not None:
        a.hunter.db.close()


def test_first_run_through_the_app(fresh):
    paths, a, call = fresh

    s, st = call("GET", "/api/state")
    assert s == 200 and not st["ready"] and not st["has_config"]
    # job screens ask the window to show setup instead of failing
    s, err = call("GET", "/api/summary")
    assert s == 409 and err["setup"]

    s, opts = call("GET", "/api/options")
    assert {"roles", "levels", "regions", "providers"} <= set(opts)

    s, st = call(
        "POST", "/api/setup", {"choices": {"roles": ["data"], "region": "canada", "cities": "Toronto"}}
    )
    assert s == 200 and st["has_config"] and st["profile_is_example"]
    assert (paths.home / ".gitignore").read_text() == "*\n"

    data = base64.b64encode(RESUME).decode()
    s, r = call("POST", "/api/resume", {"name": "resume.md", "data": data})
    t = call.wait(r["task"])
    assert t["status"] == "done", t
    assert t["result"]["roles"] == 1

    s, st = call("GET", "/api/state")
    assert st["ready"] and not st["profile_is_example"] and not st["error"]

    s, prof = call("GET", "/api/profile")
    p = prof["profile"]
    assert p["basics"]["first_name"] == "Sam"
    p["basics"]["headline"] = "Data analyst"
    p["certifications"] = ["Google Data Analytics"]
    s, r = call("PUT", "/api/profile", {"profile": p})
    assert s == 200
    saved = load_profile(paths.profile)
    assert saved.basics.headline == "Data analyst" and saved.certifications == ["Google Data Analytics"]
    assert (paths.home / "profile.prev.toml").exists()

    s, summary = call("GET", "/api/summary")
    assert s == 200 and "profile_version" in summary


def test_bad_profile_is_refused_and_file_untouched(fresh):
    paths, _, call = fresh
    call("POST", "/api/setup", {"choices": {"roles": ["software"]}})
    before = paths.profile.read_text(encoding="utf-8")
    _, prof = call("GET", "/api/profile")
    p = prof["profile"]
    p["basics"]["first_name"] = ""
    s, err = call("PUT", "/api/profile", {"profile": p})
    assert s == 400 and "first name" in err["error"]
    p["basics"]["first_name"] = "Sam"
    p["basics"]["nickname"] = "S"
    s, err = call("PUT", "/api/profile", {"profile": p})
    assert s == 400 and "nickname" in err["error"]
    assert paths.profile.read_text(encoding="utf-8") == before


def test_ai_key_goes_to_env_and_never_comes_back(fresh):
    paths, _, call = fresh
    s, err = call("PUT", "/api/settings/ai", {"provider": "groq", "api_key": "x"})
    assert s == 400  # nothing to attach it to before setup

    call("POST", "/api/setup", {"choices": {"roles": ["software"]}})
    secret = "test-key-abcdefghijklmnop9999"
    s, r = call("PUT", "/api/settings/ai", {"provider": "groq", "api_key": secret})
    assert s == 200 and r["ai"]["key_hint"] == "...9999"
    assert secret in paths.env.read_text(encoding="utf-8")
    assert secret not in paths.config.read_text(encoding="utf-8")

    _, got = call("GET", "/api/settings")
    assert secret not in json.dumps(got) and got["ai"]["has_key"]

    # leaving the key out keeps it; switching provider keeps it too
    call("PUT", "/api/settings/ai", {"provider": "openrouter"})
    assert secret in paths.env.read_text(encoding="utf-8")


def test_resume_upload_checks_the_file(fresh):
    _, _, call = fresh
    s, err = call("POST", "/api/resume", {"name": "resume.exe", "data": "AAAA"})
    assert s == 400
    s, err = call("POST", "/api/resume", {"name": "resume.pdf", "data": "not base64!"})
    assert s == 400


def test_hand_edited_file_that_breaks_is_reported(fresh):
    paths, a, call = fresh
    call("POST", "/api/setup", {"choices": {"roles": ["software"]}})
    _, r = call("POST", "/api/resume", {"name": "r.md", "data": base64.b64encode(RESUME).decode()})
    assert call.wait(r["task"])["status"] == "done"  # or it rewrites the file under us
    paths.profile.write_text("[basics\n", encoding="utf-8")
    a.reload()
    _, st = call("GET", "/api/state")
    assert "profile.toml" in st["error"]
    # the app keeps working with the last good copy
    s, _ = call("GET", "/api/summary")
    assert s == 200


def test_quit_stops_the_server(tmp_path):
    a = App(Paths(tmp_path))
    httpd, token, port = start_background(a)
    call = Client(port, token)
    s, r = call("POST", "/api/quit", {})
    assert s == 200 and r["ok"]
    time.sleep(1.0)
    with pytest.raises(OSError):
        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=1)
    httpd.server_close()


def test_window_command():
    cmd = desktop.window_command("/usr/bin/chromium", "http://127.0.0.1:5000/#t=abc", Path("/tmp/w"))
    assert cmd[0] == "/usr/bin/chromium"
    assert "--app=http://127.0.0.1:5000/#t=abc" in cmd
    assert any(c.startswith("--user-data-dir=") for c in cmd)


def test_find_browser_returns_a_real_file_or_nothing():
    b = desktop.find_browser()
    assert b == "" or Path(b).is_file()


def test_a_resume_is_read_without_ai_first(fresh, monkeypatch):
    paths, a, call = fresh
    call("POST", "/api/setup", {"choices": {"roles": ["data"], "region": "canada"}})
    s, _ = call("PUT", "/api/settings/ai", {"provider": "groq", "api_key": "gsk-test-key-for-the-test-0000"})
    assert s == 200
    asked = []

    def answer(self, system, user, max_tokens=1500):
        asked.append(user)
        raise LLMError("The AI gave no answer within 60 seconds.")

    monkeypatch.setattr(LLM, "complete", answer)
    cv = {"name": "cv.md", "data": base64.b64encode(RESUME).decode()}
    t = call.wait(call("POST", "/api/resume", cv)[1]["task"])
    assert t["status"] == "done" and t["result"]["can_ai"] and not t["result"]["used_llm"]
    assert not asked

    # the AI is a separate step, and one that fails leaves the first reading alone
    before = paths.profile.read_bytes()
    t = call.wait(call("POST", "/api/resume", {**cv, "ai": True})[1]["task"])
    assert t["status"] == "error" and "no answer within 60 seconds" in t["error"]
    assert asked and paths.profile.read_bytes() == before

    monkeypatch.setattr(LLM, "complete", lambda *a, **k: "sorry, no")
    t = call.wait(call("POST", "/api/resume", {**cv, "ai": True})[1]["task"])
    assert t["status"] == "error" and "couldn't be used" in t["error"]
    assert paths.profile.read_bytes() == before
