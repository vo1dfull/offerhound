import runpy
from pathlib import Path

from offerhound.db import DB

DEMO = Path(__file__).resolve().parent.parent / "scripts" / "demo.py"


def test_demo_script_builds_a_believable_hunt(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("OFFERHOUND_API_KEY", raising=False)
    demo = runpy.run_path(str(DEMO))
    assert demo["main"]([str(tmp_path)]) == 0
    assert "12 matches, 8 filtered out" in capsys.readouterr().out

    db = DB(tmp_path / "data" / "offerhound.db")
    jobs = {j["title"]: j for j in db.jobs(limit=100)}
    # every reject says why
    assert all(j["filtered_reason"] for j in jobs.values() if j["status"] == "filtered")
    assert jobs["Senior Backend Engineer"]["status"] == "filtered"
    assert jobs["Backend Engineer I"]["status"] == "interviewing"
    # applied 33 days ago with no news: ghosted
    assert jobs["Graduate Software Developer"]["status"] == "ghosted"
    # the profile is filled in, so the dashboard has no TODO banner
    assert "TODO City" not in (tmp_path / "profile.toml").read_text(encoding="utf-8")


def test_demo_rerun_starts_over(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("OFFERHOUND_API_KEY", raising=False)
    demo = runpy.run_path(str(DEMO))
    assert demo["main"]([str(tmp_path)]) == 0
    assert demo["main"]([str(tmp_path)]) == 0
    assert capsys.readouterr().out.count("12 matches, 8 filtered out") == 2


def test_demo_refuses_a_folder_it_did_not_make(tmp_path, monkeypatch):
    monkeypatch.delenv("OFFERHOUND_API_KEY", raising=False)
    (tmp_path / "profile.toml").write_text("[contact]\nname = 'Real Person'\n", encoding="utf-8")
    demo = runpy.run_path(str(DEMO))
    assert demo["main"]([str(tmp_path)]) == 2
    assert "Real Person" in (tmp_path / "profile.toml").read_text(encoding="utf-8")
