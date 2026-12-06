from datetime import UTC, datetime, timedelta

import pytest
from conftest import load_fixture

from offerhound import http
from offerhound.db import DB
from offerhound.models import Job
from offerhound.pipeline import Hunter
from offerhound.sources import boards, greenhouse, lever


def mk(source="greenhouse", sid="1", title="Community Intern", company="KRAFTON India", **kw):
    return Job(
        source=source,
        source_id=sid,
        company=company,
        title=title,
        location=kw.pop("location", "Remote"),
        remote=kw.pop("remote", True),
        board=kw.pop("board", "kraftonindia"),
        **kw,
    )


def test_upsert_new_update_and_close(db):
    st = db.upsert_jobs([mk(sid="1"), mk(sid="2", title="Security Intern")], board_key="kraftonindia")
    assert st["new"] == 2
    st = db.upsert_jobs([mk(sid="1", description="now with text")], board_key="kraftonindia")
    assert st["updated"] == 1 and st["closed"] == 1
    closed = db.get(mk(sid="2").id)
    assert closed["closed_at"] and closed["status"] == "closed"
    assert db.get(mk(sid="1").id)["description"] == "now with text"
    st = db.upsert_jobs([mk(sid="1"), mk(sid="2", title="Security Intern")], board_key="kraftonindia")
    assert st["reopened"] == 1 and db.get(mk(sid="2").id)["status"] == "new"


def test_close_never_touches_your_applications(db):
    db.upsert_jobs([mk(sid="1"), mk(sid="2")], board_key="kraftonindia")
    db.set_status(mk(sid="1").id, "applied")
    db.upsert_jobs([], board_key="kraftonindia")  # empty fetch is not "everything closed"...
    db.upsert_jobs([mk(sid="2")], board_key="kraftonindia")
    assert db.get(mk(sid="1").id)["status"] == "applied"


def test_cross_source_dedup_prefers_ats(db):
    board_copy = mk(source="himalayas", sid="h1", board="", title="Community Intern")
    db.upsert_jobs([board_copy])
    ats_copy = mk(source="greenhouse", sid="99", title="Community Intern")
    db.upsert_jobs([ats_copy], board_key="kraftonindia")
    assert db.get(board_copy.id)["duplicate_of"] == ats_copy.id
    assert db.get(ats_copy.id)["duplicate_of"] is None
    later_board = mk(source="remoteok", sid="r1", board="", title="Community Intern")
    db.upsert_jobs([later_board])
    assert db.get(later_board.id)["duplicate_of"] == ats_copy.id


def test_status_events_stats_followups(db):
    db.upsert_jobs([mk(sid="1"), mk(sid="2", title="Growth Intern")])
    a, b = mk(sid="1").id, mk(sid="2").id
    db.set_status(a, "applied", "via copilot")
    db.set_status(b, "applied")
    db.set_status(b, "interviewing")
    with pytest.raises(ValueError):
        db.set_status(a, "hired!!")
    assert db.get(a)["applied_at"]
    assert any("via copilot" in e["detail"] for e in db.events(a))
    s = db.stats()
    assert s["applied_total"] == 2 and s["response_rate"] == 50.0 and s["interview_rate"] == 50.0
    old = (datetime.now(UTC) - timedelta(days=10)).isoformat()
    with db.tx() as c:
        c.execute("UPDATE jobs SET applied_at = ?, status_changed = ? WHERE id = ?", (old, old, a))
    assert [j["id"] for j in db.follow_ups(7)] == [a]
    assert db.auto_ghost(5) == 1 and db.get(a)["status"] == "ghosted"


def test_weekly_chart_keeps_the_quiet_weeks(db):
    assert db.stats()["weekly_applied"] == []
    db.upsert_jobs([mk(sid="1"), mk(sid="2", title="Growth Intern")])
    now = datetime.now(UTC)
    for sid, weeks_ago in (("1", 4), ("2", 1)):
        job = mk(sid=sid).id
        db.set_status(job, "applied")
        with db.tx() as c:
            when = (now - timedelta(weeks=weeks_ago)).isoformat()
            c.execute("UPDATE jobs SET applied_at = ? WHERE id = ?", (when, job))
    weekly = db.stats()["weekly_applied"]
    assert [w["n"] for w in weekly] == [1, 0, 0, 1, 0]
    monday = now.date() - timedelta(days=now.weekday())
    assert weekly[-1]["week"] == monday.isoformat()


def test_find_by_prefix_and_update_whitelist(db):
    db.upsert_jobs([mk(sid="1")])
    jid = mk(sid="1").id
    assert db.find(jid[:6])["id"] == jid
    with pytest.raises(ValueError):
        db.update(jid, status="applied")  # status changes must go through set_status (audit trail)


def test_schema_version_guard(tmp_path):
    path = tmp_path / "x.db"
    DB(path).close()
    import sqlite3

    c = sqlite3.connect(path)
    c.execute("PRAGMA user_version = 99")
    c.commit()
    c.close()
    with pytest.raises(RuntimeError, match="newer"):
        DB(path)


@pytest.fixture
def patched_sources(monkeypatch):
    monkeypatch.setattr(
        greenhouse,
        "fetch",
        lambda slug, company="": greenhouse.parse(load_fixture("greenhouse.json"), slug, company),
    )
    monkeypatch.setattr(
        lever, "fetch", lambda slug, company="": lever.parse(load_fixture("lever.json"), slug, company)
    )
    monkeypatch.setattr(
        boards, "fetch_himalayas", lambda *a, **k: boards.parse_himalayas(load_fixture("himalayas.json"))
    )
    monkeypatch.setattr(
        boards, "fetch_remoteok", lambda *a, **k: boards.parse_remoteok(load_fixture("remoteok.json"))
    )
    monkeypatch.setattr(
        boards, "fetch_remotive", lambda *a, **k: boards.parse_remotive(load_fixture("remotive.json"))
    )


def test_full_hunt(home, cfg, profile, db, patched_sources):
    h = Hunter(home, cfg, profile, db, log=lambda m: None)
    rep = h.run()
    assert not rep.errors, rep.errors
    assert sum(rep.fetched.values()) == 4 + 2 + 2 + 1 + 1
    titles = {j["title"] for j in rep.matched}
    assert "Community & Social Media Intern" in titles
    assert "Game Community Associate (Intern)" in titles
    assert "Content Writer (Gaming)" in titles
    assert "Senior Brand Manager" not in titles
    assert "Backend Engineer" not in titles  # Remote - US
    filtered = {j["title"]: j["filtered_reason"] for j in db.jobs(statuses=["filtered"])}
    assert "Senior Brand Manager" in filtered and filtered["Senior Brand Manager"]
    assert rep.matched == sorted(rep.matched, key=lambda j: -j["score"])

    # second run inside the refresh window doesn't refetch
    rep2 = h.run()
    assert rep2.fetched == {} and set(rep2.skipped_sources) >= {"himalayas", "remoteok", "remotive"}


def test_source_error_doesnt_kill_the_run(home, cfg, profile, db, patched_sources, monkeypatch):
    def boom(slug, company=""):
        raise http.HttpError("https://api.lever.co/x", 503, "down")

    monkeypatch.setattr(lever, "fetch", boom)
    rep = Hunter(home, cfg, profile, db, log=lambda m: None).run()
    assert any("Dream Sports" in e for e in rep.errors)
    assert rep.fetched.get("KRAFTON India") == 4


def test_llm_scoring_budget_and_cache(home, cfg, profile, db, patched_sources, fake_llm):
    cfg.llm.max_scores_per_run = 2
    h = Hunter(home, cfg, profile, db, log=lambda m: None)
    h.llm = fake_llm(json_replies=[{"score": 90, "why": ["great"], "red_flags": []}] * 10)
    rep = h.run()
    assert rep.llm_scored == 2
    calls_before = len(h.llm.calls)
    h.score(rescore=True)
    # already-reviewed jobs are cached; only new budget is spent
    assert len(h.llm.calls) - calls_before <= 2
    reviewed = [j for j in db.jobs(statuses=["matched"]) if j["llm_score"] == 90]
    assert len(reviewed) >= 2


def test_hunts_leave_the_shared_ai_alone(home, cfg, profile, db, patched_sources, fake_llm):
    # the shared AI is a few requests a day per person: fit checks and tailoring only
    h = Hunter(home, cfg, profile, db, log=lambda m: None)
    h.llm = fake_llm(json_replies=[{"score": 90, "why": ["great"], "red_flags": []}] * 10)
    h.llm.is_shared = True
    rep = h.run()
    assert rep.llm_scored == 0 and h.llm.calls == []
    assert db.jobs(statuses=["matched"])  # keyword scores still rank everything


def test_add_job_is_never_filtered(home, cfg, profile, db):
    from offerhound.sources import manual_job

    h = Hunter(home, cfg, profile, db, log=lambda m: None)
    job = manual_job(
        "Accountant", "Some Bank", "spreadsheets all day, 5+ years of experience", location="Mumbai"
    )
    jid = h.add_job(job)
    row = db.get(jid)
    assert row["status"] == "matched" and row["score"] is not None


def test_tailor_job_writes_files(home, cfg, profile, db, patched_sources):
    h = Hunter(home, cfg, profile, db, log=lambda m: None)
    h.run()
    jid = next(j["id"] for j in db.jobs(statuses=["matched"]) if j["source"] == "lever")
    res = h.tailor_job(jid)
    html_path = res["resume_html"]
    assert html_path.endswith(".html") and "Aarav_Test_Resume_Dream_Sports" in html_path
    content = open(html_path, encoding="utf-8").read()
    assert "Brands Built Right" in content and "194,607" in content
    assert db.get(jid)["status"] == "tailored"
    assert "resume_html" in db.artifacts(jid)
