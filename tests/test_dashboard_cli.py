import json
import urllib.error
import urllib.request

import pytest

from offerhound.cli import main
from offerhound.dashboard.server import start_background
from offerhound.models import Job
from offerhound.pipeline import Hunter


def req(port, path, token=None, method="GET", body=None, host=None, ctype="application/json"):
    headers = {}
    if token:
        headers["X-OH-Token"] = token
    if host:
        headers["Host"] = host
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = ctype
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            raw = resp.read()
            return resp.status, (
                json.loads(raw) if resp.headers.get_content_type() == "application/json" else raw
            )
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


@pytest.fixture
def server(home, cfg, profile, db):
    h = Hunter(home, cfg, profile, db, log=lambda m: None)
    db.upsert_jobs(
        [
            Job(
                source="greenhouse",
                source_id="1",
                company="KRAFTON India",
                title="Community Intern",
                location="Remote - India",
                remote=True,
                description="gaming community discord esports",
                board="kraftonindia",
            )
        ]
    )
    h.score()
    httpd, token, port = start_background(h)
    yield h, token, port
    httpd.shutdown()
    httpd.server_close()


def test_static_served_without_token(server):
    _, _, port = server
    status, body = req(port, "/")
    assert status == 200 and b"offerhound" in body
    assert req(port, "/app.js")[0] == 200
    assert req(port, "/../config.py")[0] == 404


def test_api_requires_token(server):
    _, token, port = server
    assert req(port, "/api/summary")[0] == 401
    assert req(port, "/api/summary", token="wrong")[0] == 401
    status, data = req(port, "/api/summary", token=token)
    assert status == 200 and data["stats"]["counts"]["matched"] == 1


def test_dns_rebinding_blocked(server):
    _, token, port = server
    assert req(port, "/api/summary", token=token, host="evil.example.com")[0] == 403


def test_post_requires_json_content_type(server):
    h, token, port = server
    jid = h.db.jobs()[0]["id"]
    status, _ = req(
        port,
        f"/api/job/{jid}/status",
        token=token,
        method="POST",
        body={"status": "skipped"},
        ctype="text/plain",
    )
    assert status == 400
    assert h.db.get(jid)["status"] == "matched"


def test_job_flow(server):
    h, token, port = server
    status, data = req(port, "/api/jobs?tab=matches", token=token)
    assert status == 200 and len(data["jobs"]) == 1
    jid = data["jobs"][0]["id"]
    status, detail = req(port, f"/api/job/{jid}", token=token)
    assert detail["job"]["description"].startswith("gaming")
    assert (
        req(port, f"/api/job/{jid}/status", token=token, method="POST", body={"status": "shortlisted"})[0]
        == 200
    )
    assert req(port, f"/api/job/{jid}/status", token=token, method="POST", body={"status": "bogus"})[0] == 400
    assert (
        req(port, f"/api/job/{jid}/note", token=token, method="POST", body={"note": "Recruiter: Priya"})[0]
        == 200
    )
    assert "Priya" in h.db.get(jid)["notes"]
    assert req(port, "/api/jobs?tab=shortlist", token=token)[1]["jobs"][0]["id"] == jid
    assert req(port, "/api/job/ffffffffffff", token=token)[0] == 404


def test_add_manual_job(server):
    h, token, port = server
    status, data = req(
        port,
        "/api/add",
        token=token,
        method="POST",
        body={"title": "Esports Intern", "company": "Rooter", "description": "stream ops, Discord"},
    )
    assert status == 200 and h.db.get(data["id"])["status"] == "matched"
    assert req(port, "/api/add", token=token, method="POST", body={"url": "javascript:alert(1)"})[0] == 400
    assert req(port, "/api/add", token=token, method="POST", body={})[0] == 400


def test_file_serving_is_jailed(server, home):
    h, token, port = server
    jid = h.db.jobs()[0]["id"]
    d = home.job_dir(jid)
    d.mkdir(parents=True)
    (d / "resume.html").write_text("<p>hi</p>")
    (home.home / "secret.txt").write_text("nope")
    assert req(port, f"/files/{jid}/resume.html?t={token}")[0] == 200
    assert req(port, f"/files/{jid}/..%2Fsecret.txt?t={token}")[0] == 404
    assert req(port, f"/files/{jid}/resume.html")[0] == 401


def test_answers_put(server, home):
    h, token, port = server
    jid = h.db.jobs()[0]["id"]
    body = {"answers": [{"label": "Why us?", "answer": "Because games.", "edited": True}]}
    assert req(port, f"/api/job/{jid}/answers", token=token, method="PUT", body=body)[0] == 200
    saved = json.loads((home.job_dir(jid) / "answers.json").read_text())
    assert saved[0]["source"] == "you" and saved[0]["answer"] == "Because games."


def test_cli_end_to_end(tmp_path, capsys):
    home = str(tmp_path / "hunt")
    assert main(["--home", home, "init"]) == 0
    assert (tmp_path / "hunt" / ".gitignore").read_text() == "*\n"
    assert main(["--home", home, "doctor", "--offline"]) == 0
    jd = tmp_path / "jd.txt"
    jd.write_text("Community and content role at a gaming studio. Discord, YouTube.")
    assert (
        main(
            [
                "--home",
                home,
                "add",
                "--text",
                str(jd),
                "--title",
                "Community Intern",
                "--company",
                "Indie Co",
                "--location",
                "Remote",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "added Community Intern @ Indie Co" in out
    assert main(["--home", home, "list"]) == 0
    jid = out.split("(id ")[1][:7]
    assert main(["--home", home, "status", jid, "applied", "--note", "sent"]) == 0
    assert main(["--home", home, "show", jid]) == 0
    csv_path = tmp_path / "out.csv"
    assert main(["--home", home, "export", "--out", str(csv_path)]) == 0
    assert "Community Intern" in csv_path.read_text(encoding="utf-8-sig")
    assert main(["--home", home, "show", "zzzzzz"]) == 1
    assert main(["--home", home, "schedule"]) == 0


def test_cli_reports_config_errors(tmp_path, capsys):
    assert main(["--home", str(tmp_path), "list"]) == 2
    assert "Run `offerhound init` first" in capsys.readouterr().out
