import itertools
import json
import zipfile
from pathlib import Path

import pytest

from offerhound import browser, filters, presets, resume_import, settings
from offerhound.cli import main
from offerhound.companies import COMPANIES
from offerhound.config import load_config, load_profile, resolve_home

FIXTURES = Path(__file__).parent / "fixtures"


# --------------------------------------------------------------------------- #
# Presets
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("role, level", list(itertools.product(presets.ROLES, presets.LEVELS)))
def test_every_role_and_level_renders_a_valid_config(tmp_path, role, level):
    for region in ("india", "us", "europe", "anywhere"):
        c = presets.Choices(roles=[role], level=level, region=region, industry="gaming")
        p = tmp_path / "c.toml"
        p.write_text(presets.render_config(c), encoding="utf-8")
        cfg = load_config(p)
        assert cfg.tracks[0].name == presets.ROLES[role].name
        assert cfg.search.max_years_experience == presets.LEVELS[level].max_years
        assert cfg.companies and all(co.slug for co in cfg.companies)


def test_company_list_is_clean():
    keys = [(c["ats"], c["slug"]) for c in COMPANIES]
    assert len(keys) == len(set(keys)), "duplicate board"
    valid = {"greenhouse", "lever", "ashby", "workable", "smartrecruiters"}
    assert all(c["ats"] in valid and c["tags"] for c in COMPANIES)


def test_pick_companies_prefers_region_and_industry():
    india = presets.pick_companies(presets.Choices(roles=["software"], region="india"))
    assert "in" in india[0]["tags"]
    gaming = presets.pick_companies(presets.Choices(roles=["marketing"], industry="gaming"))
    assert "gaming" in gaming[0]["tags"] and gaming[0]["industry"] is True
    security = presets.pick_companies(presets.Choices(roles=["security"]))
    assert all("security" in c["tags"] for c in security)
    assert len(presets.pick_companies(presets.Choices(roles=list(presets.ROLES)))) == 40


def test_choices_validation():
    with pytest.raises(ValueError, match="unknown role"):
        presets.Choices(roles=["astronaut"]).validate()
    with pytest.raises(ValueError, match="at least one city"):
        presets.Choices(remote=False).validate()


def _job(title, desc="", location="Remote (Worldwide)", seniority=None):
    return {
        "title": title,
        "description": desc,
        "location": location,
        "remote": True,
        "extra": {"seniority": seniority or []},
        "posted_at": None,
    }


def _cfg(tmp_path, level, region="anywhere"):
    p = tmp_path / f"{level}.toml"
    p.write_text(
        presets.render_config(presets.Choices(roles=["software"], level=level, region=region)),
        encoding="utf-8",
    )
    return load_config(p)


def test_senior_config_keeps_senior_roles_and_drops_internships(tmp_path):
    cfg = _cfg(tmp_path, "senior")
    assert filters.check(_job("Senior Backend Engineer", seniority=["Senior"]), cfg).passed
    assert not filters.check(_job("Software Engineering Intern"), cfg).passed
    assert not filters.check(_job("Backend Engineer", seniority=["Entry-level"]), cfg).passed


def test_entry_config_drops_senior_roles(tmp_path):
    cfg = _cfg(tmp_path, "entry")
    assert filters.check(_job("Junior Software Engineer"), cfg).passed
    assert not filters.check(_job("Senior Backend Engineer"), cfg).passed
    assert not filters.check(_job("Backend Engineer", seniority=["Senior"]), cfg).passed
    assert not filters.check(_job("Backend Engineer", "Requires 5+ years of experience in Go"), cfg).passed


def test_region_rules(tmp_path):
    us = _cfg(tmp_path, "mid", "us")
    assert filters.check(_job("Backend Engineer", location="Remote - US"), us).passed
    assert not filters.check(_job("Backend Engineer", location="Remote - Canada"), us).passed
    india = _cfg(tmp_path, "mid", "india")
    assert filters.check(_job("Backend Engineer", location="Remote (India)"), india).passed
    assert not filters.check(_job("Backend Engineer", location="Remote (US only)"), india).passed


# --------------------------------------------------------------------------- #
# Resume import
# --------------------------------------------------------------------------- #


def _roundtrip(tmp_path, imp):
    p = tmp_path / "profile.toml"
    p.write_text(resume_import.render_profile(imp, "resume"), encoding="utf-8")
    return load_profile(p)


def test_rule_based_import(tmp_path):
    imp = resume_import.import_resume(FIXTURES / "resume_sample.txt")
    b = imp.data["basics"]
    assert (b["first_name"], b["last_name"]) == ("Maya", "Rao")
    assert b["email"] == "maya.rao@example.com" and b["phone"].endswith("555-0134")
    assert b["github"] == "https://github.com/mayarao" and b["portfolio"] == "https://mayarao.dev"
    exp = imp.data["experience"]
    assert [(e["company"], e["title"]) for e in exp] == [
        ("Ledgerline", "Software Engineering Intern"),
        ("Parcelly", "Backend Intern"),
    ]
    assert exp[0]["start"] == "Jun 2025" and len(exp[0]["bullets"]) == 3
    assert imp.data["education"][0]["school"] == "Westbrook University"
    assert imp.data["education"][0]["degree"] == "B.S. Computer Science"
    assert "Redis" in imp.data["skills"]["tools"]
    prof = _roundtrip(tmp_path, imp)
    assert prof.basics.full_name == "Maya Rao" and len(prof.bullets()) == 6


def test_docx_import(tmp_path):
    body = "".join(
        f"<w:p>{'<w:pPr><w:numPr/></w:pPr>' if b else ''}<w:r><w:t>{t}</w:t></w:r></w:p>"
        for t, b in [
            ("Sam Lee", False),
            ("sam@example.com", False),
            ("Experience", False),
            ("Data Analyst Intern | Northwind | Jan 2025 - Present", False),
            ("Built dashboards in Tableau &amp; SQL used by 12 teams", True),
            ("Skills", False),
            ("SQL, Tableau, Python", False),
        ]
    )
    xml = f'<?xml version="1.0"?><w:document xmlns:w="x"><w:body>{body}</w:body></w:document>'
    path = tmp_path / "cv.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)
    text = resume_import.extract_text(path)
    assert "• Built dashboards in Tableau & SQL" in text
    imp = resume_import.heuristic(text)
    assert imp.data["experience"][0]["company"] == "Northwind"
    assert imp.data["experience"][0]["end"] == ""  # Present


def test_json_resume_import(tmp_path):
    src = {
        "basics": {
            "name": "Ana Silva",
            "email": "ana@example.com",
            "label": "Product designer",
            "location": {"city": "Lisbon", "countryCode": "PT"},
            "profiles": [{"network": "LinkedIn", "url": "https://linkedin.com/in/ana"}],
        },
        "work": [
            {
                "name": "Acme",
                "position": "Designer",
                "startDate": "2023-01",
                "highlights": ["Led 3 redesigns"],
            }
        ],
        "skills": [{"name": "Design", "keywords": ["Figma", "Prototyping"]}],
    }
    p = tmp_path / "resume.json"
    p.write_text(json.dumps(src), encoding="utf-8")
    imp = resume_import.import_resume(p)
    assert imp.data["basics"]["location"] == "Lisbon, PT"
    assert imp.data["basics"]["linkedin"] == "https://linkedin.com/in/ana"
    assert imp.data["skills"]["design"] == ["Figma", "Prototyping"]
    assert _roundtrip(tmp_path, imp).experience[0].bullets == ["Led 3 redesigns"]


def test_ai_import_drops_invented_facts(fake_llm):
    text = (FIXTURES / "resume_sample.txt").read_text(encoding="utf-8")
    llm = fake_llm(
        json_replies=[
            {
                "basics": {"first_name": "Maya", "last_name": "Rao", "email": "maya.rao@example.com"},
                "experience": [
                    {
                        "company": "Ledgerline",
                        "title": "Software Engineering Intern",
                        "bullets": [
                            "Built a payments reconciliation service in Go that cut manual review time by 35%",
                            "Cut cloud costs by 60% using Kubernetes",  # invented number + tool
                        ],
                    },
                    {"company": "Globex", "title": "Staff Engineer", "bullets": []},  # invented employer
                ],
                "skills": {"tools": ["Redis", "Kafka"]},  # Kafka isn't in the resume
            }
        ]
    )
    imp = resume_import.with_llm(text, llm)
    exp = imp.data["experience"]
    assert exp[0]["bullets"] == [
        "Built a payments reconciliation service in Go that cut manual review time by 35%"
    ]
    assert exp[1]["company"].startswith("TODO check")
    assert imp.data["skills"]["tools"] == ["Redis"]
    assert any("Dropped 1 line" in n for n in imp.notes) and any("Kafka" in n for n in imp.notes)


def test_unsupported_and_empty_files(tmp_path):
    (tmp_path / "a.doc").write_bytes(b"x")
    with pytest.raises(resume_import.ImportFailed, match="aren't supported"):
        resume_import.extract_text(tmp_path / "a.doc")
    (tmp_path / "b.txt").write_text("hi")
    with pytest.raises(resume_import.ImportFailed, match="almost no text"):
        resume_import.extract_text(tmp_path / "b.txt")


# --------------------------------------------------------------------------- #
# Browser fallback
# --------------------------------------------------------------------------- #


def test_browser_falls_back_to_installed_browsers(monkeypatch):
    monkeypatch.setattr(browser, "_working_channel", None)
    tried = []

    class Chromium:
        def launch(self, channel=None, **kw):
            tried.append(channel)
            if channel is None:  # Playwright's own Chromium was never downloaded
                raise RuntimeError("BrowserType.launch: Executable doesn't exist at /x/chrome")
            return "browser"

    class P:
        chromium = Chromium()

    b, channel = browser.launch(P(), "")
    expected = "msedge" if browser.os.name == "nt" else "chrome"
    assert (b, channel, tried) == ("browser", expected, [None, expected])


def test_browser_other_errors_are_not_swallowed(monkeypatch):
    monkeypatch.setattr(browser, "_working_channel", None)

    class P:
        class chromium:  # noqa: N801
            @staticmethod
            def launch(channel=None, **kw):
                raise ValueError("bad viewport")

    with pytest.raises(ValueError):
        browser.launch(P(), "")


# --------------------------------------------------------------------------- #
# CLI setup
# --------------------------------------------------------------------------- #


def test_init_with_flags_and_resume(tmp_path, capsys):
    home = tmp_path / "hunt"
    rc = main(
        [
            "--home",
            str(home),
            "init",
            "--roles",
            "software,data",
            "--level",
            "junior",
            "--region",
            "europe",
            "--cities",
            "Berlin, Munich",
            "--industry",
            "fintech",
            "--resume",
            str(FIXTURES / "resume_sample.txt"),
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0, out
    cfg = load_config(home / "offerhound.toml")
    assert [t.name for t in cfg.tracks] == ["Software engineering", "Data & analytics"]
    onsite = cfg.search.location.onsite
    assert onsite[:2] == ["berlin", "munich"] and "muenchen" in onsite  # aliases come along
    assert cfg.scoring.industry_bonus == 12
    assert load_profile(home / "profile.toml").basics.full_name == "Maya Rao"
    assert "profile.toml built from your resume: Maya Rao" in out
    # the app's Settings screen starts from what init was told
    picked = settings.load_choices(resolve_home(str(home)))
    assert (picked.roles, picked.region) == (["software", "data"], "europe")
    assert picked.cities == ["Berlin", "Munich"]
    # Re-running never clobbers the profile, and import-resume backs it up.
    assert main(["--home", str(home), "init", "--yes", "--force"]) == 0
    assert load_profile(home / "profile.toml").basics.full_name == "Maya Rao"
    assert main(["--home", str(home), "import-resume", str(FIXTURES / "resume_sample.txt")]) == 0
    assert list(home.glob("profile.backup-*.toml"))


def test_init_rejects_bad_flags(tmp_path, capsys):
    assert main(["--home", str(tmp_path), "init", "--roles", "astronaut"]) == 2
    assert "unknown role" in capsys.readouterr().out


def test_bare_command_points_newcomers_to_init(tmp_path, capsys):
    assert main(["--home", str(tmp_path / "nothing")]) == 0
    assert "offerhound init" in capsys.readouterr().out
