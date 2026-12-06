import os
import tomllib
from dataclasses import replace

import pytest

from offerhound import fit, insights, presets, settings
from offerhound.config import ConfigError, Paths, load_config, load_profile
from offerhound.resume_import import heuristic

# ---------------------------------------------------------------- .env / AI


def test_write_key_replaces_and_removes(tmp_path, monkeypatch):
    monkeypatch.delenv("OH_TEST_KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text("# my notes\nOTHER=1\nOH_TEST_KEY=old\n", encoding="utf-8")
    settings.write_key(env, "new-value", name="OH_TEST_KEY")
    text = env.read_text(encoding="utf-8")
    assert "OH_TEST_KEY=new-value" in text and "old" not in text
    assert "# my notes" in text and "OTHER=1" in text
    assert os.environ["OH_TEST_KEY"] == "new-value"

    settings.write_key(env, "", name="OH_TEST_KEY")
    assert "OH_TEST_KEY" not in os.environ

    with pytest.raises(ValueError):
        settings.write_key(env, "abc\nEVIL=1", name="OH_TEST_KEY")


def test_save_ai_never_echoes_the_key(home, monkeypatch):
    monkeypatch.setenv(settings.KEY_ENV, "")  # so the key written below is removed afterwards
    settings.save_ai(home, "groq", api_key="test-key-abcdefghijklmnop1234")
    llm = load_config(home.config).llm
    view = settings.ai_view(llm)
    assert view["provider"] == "groq" and view["has_key"]
    assert view["key_hint"] == "...1234"
    assert "abcdefgh" not in str(view)
    # the key lives in .env, not in the config file
    assert "test-key-" not in home.config.read_text(encoding="utf-8")
    assert "test-key-abcdefghijklmnop1234" in home.env.read_text(encoding="utf-8")


def test_save_ai_rejects_bad_input(home):
    with pytest.raises(ValueError):
        settings.save_ai(home, "made-up-provider")
    with pytest.raises(ValueError):
        settings.save_ai(home, "custom", model="m", base_url="ftp://nope")


def test_save_choices_keeps_ai_settings(tmp_path):
    paths = Paths(tmp_path)
    c = presets.Choices(roles=["data"], level="entry", region="canada", cities=["Toronto"])
    settings.save_choices(paths, c)
    settings.save_ai(paths, "gemini")
    settings.save_choices(paths, replace(c, roles=["data", "software"]))
    cfg = load_config(paths.config)
    assert "generativelanguage" in cfg.llm.base_url
    assert settings.load_choices(paths).roles == ["data", "software"]
    assert (tmp_path / "offerhound.prev.toml").exists()


# ------------------------------------------------------------------ profile


def test_render_profile_round_trips(profile):
    p = replace(profile, certifications=["AWS Cloud Practitioner"], achievements=["Won a CTF"])
    text = settings.render_profile(p)
    data = tomllib.loads(text)
    assert data["certifications"] == ["AWS Cloud Practitioner"]
    assert "certifications" not in data["skills"]
    assert settings.render_profile(settings.profile_from(data)) == text


def test_save_profile_restores_old_file_if_new_one_breaks(home, profile, monkeypatch):
    before = home.profile.read_text(encoding="utf-8")
    monkeypatch.setattr(settings, "render_profile", lambda p: "[basics\nbroken")
    with pytest.raises(ValueError):
        settings.save_profile(home, profile)
    assert home.profile.read_text(encoding="utf-8") == before


def test_profile_needs_a_first_name(profile):
    from dataclasses import asdict

    data = asdict(profile)
    data["basics"]["first_name"] = " "
    with pytest.raises(ValueError):
        settings.profile_from(data)
    data["basics"]["first_name"] = "Sam"
    data["basics"]["shoe_size"] = "9"
    with pytest.raises(ConfigError):
        settings.profile_from(data)


def test_old_profiles_with_certs_under_skills_still_load(tmp_path):
    f = tmp_path / "profile.toml"
    f.write_text(
        '[basics]\nfirst_name = "Sam"\nlast_name = "Rivera"\n\n[skills]\ncore = ["SQL"]\n\n'
        'certifications = ["Google Data Analytics"]\nachievements = []\n',
        encoding="utf-8",
    )
    p = load_profile(f)
    assert p.certifications == ["Google Data Analytics"]
    assert list(p.skills) == ["core"]


def test_example_profile_keeps_lists_at_top_level():
    from importlib import resources

    text = (resources.files("offerhound") / "examples" / "profile.example.toml").read_text(encoding="utf-8")
    data = tomllib.loads(text)
    assert "certifications" in data and "certifications" not in data["skills"]


# ------------------------------------------------------------ resume import

MD_RESUME = """# Sam Rivera

sam@example.com | Toronto, Canada

## Experience

### Data Analyst, Northwind Logistics
Jun 2023 - Present

- Built a **Power BI** dashboard used by 40 dispatchers

## Projects

### Bike share forecast
Python, scikit-learn

- Predicted daily rentals from weather data

## Education

BSc Statistics, University of Toronto
2019 - 2023
"""


def test_markdown_resume_without_ai():
    d = heuristic(MD_RESUME).data
    b = d["basics"]
    assert (b["first_name"], b["last_name"], b["location"]) == ("Sam", "Rivera", "Toronto, Canada")
    assert d["experience"][0]["title"] == "Data Analyst"
    assert d["experience"][0]["bullets"] == ["Built a Power BI dashboard used by 40 dispatchers"]
    assert d["projects"][0]["name"] == "Bike share forecast"
    assert d["projects"][0]["tech"] == ["Python", "scikit-learn"]
    edu = d["education"][0]
    assert (edu["school"], edu["degree"]) == ("University of Toronto", "BSc Statistics")


def test_pdf_bullet_glyphs_and_control_characters(tmp_path):
    # what PDF exports leave in the text: DEL or symbol-font bullets, page breaks, icon glyphs
    raw = (
        "Sam Rivera\n sam@example.com | Toronto, Canada\n\n"
        "Experience\n\nData Analyst, Northwind Logistics\nJun 2023 - Present\n"
        "\x7f Built a Power BI dashboard used by 40 dispatchers\n"
        " Wrote SQL views over the shipments database\x0c"
        "Skills\n\nPython, SQL​, Power BI\n"
    )
    f = tmp_path / "resume.txt"
    f.write_text(raw, encoding="utf-8")
    from offerhound import resume_import

    text = resume_import.extract_text(f)
    assert not any(ord(c) < 32 and c not in "\n\t" or 0x7F <= ord(c) <= 0x9F for c in text)
    imp = resume_import.heuristic(text)
    assert imp.data["experience"][0]["bullets"] == [
        "Built a Power BI dashboard used by 40 dispatchers",
        "Wrote SQL views over the shipments database",
    ]
    assert "SQL" in imp.data["skills"]["core"]

    out = tmp_path / "profile.toml"
    out.write_text('[basics]\nfirst_name = "Old"\nlast_name = "Copy"\n', encoding="utf-8")
    backup = resume_import.write_profile(imp, out, "resume.txt")
    assert load_profile(out).basics.first_name == "Sam"
    assert backup and "Old" in backup.read_text(encoding="utf-8")


def test_toml_writers_escape_del():
    from offerhound.text import toml_str

    s = toml_str('a\x7fb "q" \\ \n')
    assert "\x7f" not in s
    assert tomllib.loads(f"x = {s}")["x"] == 'a\x7fb "q" \\ \n'


def test_import_that_would_not_load_leaves_profile_alone(tmp_path, monkeypatch):
    from offerhound import resume_import

    out = tmp_path / "profile.toml"
    out.write_text('[basics]\nfirst_name = "Old"\nlast_name = "Copy"\n', encoding="utf-8")
    monkeypatch.setattr(resume_import, "render_profile", lambda imp, name="": "[basics\n")
    with pytest.raises(resume_import.ImportFailed):
        resume_import.write_profile(resume_import.heuristic(MD_RESUME), out)
    assert 'first_name = "Old"' in out.read_text(encoding="utf-8")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["profile.toml"]


# --------------------------------------------------------------- fit check

POSTING = {
    "title": "Growth Marketing Intern",
    "company": "Example Games",
    "description": (
        "What you need:\n"
        "- Experience running LinkedIn content\n"
        "- Comfortable with LinkedIn Sales Navigator\n"
        "- 2+ years of paid ads management\n"
        "Nice to have:\n"
        "- Some Python\n"
    ),
}


def fit_reply():
    return {
        "requirements": [
            {
                "text": "Experience running LinkedIn content",
                "must": True,
                "status": "met",
                "evidence": "Ran the founder's LinkedIn end to end",
            },
            {
                "text": "Comfortable with LinkedIn Sales Navigator",
                "must": True,
                "status": "met",
                "evidence": "build ICP lists with LinkedIn Sales Navigator",
            },
            # the model claims this, the profile doesn't back it
            {
                "text": "2+ years of paid ads management",
                "must": True,
                "status": "met",
                "evidence": "Managed a $20k monthly Google Ads budget",
            },
            # not in the posting
            {"text": "Fluent in Japanese", "must": True, "status": "missing", "evidence": ""},
            {
                "text": "Some Python",
                "must": False,
                "status": "partial",
                "evidence": "Picked up a Python side project",
            },
        ],
        "lead_with": [
            "Ran the founder's LinkedIn end to end: wrote 77+ organic posts reaching 194,607 impressions in about 15 weeks",
            "Shipped a viral TikTok campaign",  # not in the profile, must not survive
        ],
    }


def test_fit_check_keeps_only_what_it_can_prove(profile, fake_llm):
    llm = fake_llm(json_replies=[fit_reply()])
    result = fit.check(POSTING, profile, llm)

    texts = [r.text for r in result.requirements]
    assert "Fluent in Japanese" not in texts and result.dropped == 1

    ads = next(r for r in result.requirements if "paid ads" in r.text)
    assert ads.status == "missing" and ads.evidence == "" and result.unproven == 1

    li = next(r for r in result.requirements if "LinkedIn content" in r.text)
    # evidence is the whole real line, not the model's excerpt
    assert li.evidence.startswith("Ran the founder's LinkedIn end to end: wrote 77+")

    assert result.lead_with == [fit_reply()["lead_with"][0]]
    assert result.verdict == "stretch"  # 2 of 3 must-haves
    assert "2 of 3" in result.summary and "paid ads" in result.summary


def test_fit_check_refuses_without_material(profile, fake_llm):
    with pytest.raises(ValueError):
        fit.check({"title": "x", "description": ""}, profile, fake_llm())
    with pytest.raises(ValueError):
        fit.check(POSTING, profile, fake_llm(json_replies=[{"requirements": []}]))


def test_verdict_thresholds():
    R = fit.Requirement
    assert fit.verdict_for([R("a", True, "met"), R("b", True, "met")])[0] == "apply"
    assert fit.verdict_for([R("a", True, "met"), R("b", True, "missing")])[0] == "stretch"
    assert fit.verdict_for([R("a", True, "missing"), R("b", True, "missing")])[0] == "skip"


# ----------------------------------------------------------------- insights


def test_skill_gaps_sorts_terms_into_buckets(cfg, profile):
    jobs = [
        {"title": "Growth intern", "description": "linkedin sales navigator, canva, figma, hubspot"},
        {"title": "Content intern", "description": "canva and figma, hubspot reporting"},
        {"title": "Community", "description": "discord, figma, canva, linkedin sales navigator"},
        {"title": "Social", "description": "figma canva tiktok"},
    ]
    gaps = insights.skill_gaps(jobs, cfg, profile)
    terms = {k: [r["term"].lower() for r in gaps[k]] for k in ("missing", "unproven", "strong")}
    assert "figma" in terms["missing"]  # wanted by all four, not in the profile
    assert "canva" in terms["unproven"]  # listed as a skill, never shown in a bullet
    assert "linkedin sales navigator" in terms["strong"]  # used in a bullet
    assert gaps["missing"][0]["count"] == 4


def test_skill_gaps_needs_a_few_jobs(cfg, profile):
    assert insights.skill_gaps([{"title": "a", "description": "figma"}], cfg, profile)["missing"] == []


WRAPPED = """Sam Rivera
sam@example.com | +1 555 0100 | Toronto, Canada | github.com/samrivera-example
SUMMARY
Analyst who likes messy data.
EXPERIENCE
DATA ANALYST (PART-TIME) | HARBOUR FREIGHT June 2023 – Present
• Built the weekly late-delivery report. Pulled shipment records from three systems and
matched them on order number, so dispatch stopped arguing about whose number was right.
• Cut the time to close the month by moving the finance team's copy-paste steps to SQL and
Python scripts.
• Ran a survey of 40 drivers and turned the answers into a shift plan that 12 depots use in
2024 and later.
12,400 rows cleaned | 3 systems joined | 40 drivers asked
Figures are from internal dashboards.
Globex Corporation
Junior Analyst, Jan 2021 - May 2023
• Kept the sales dashboard running and answered questions about it from six regional teams
every week.
PROJECTS
• BusTimes – Live arrival times for Toronto buses on one page without any ads or logins at
bustimes-example.app.
• Pantry – Counts what is in the kitchen and says what to cook with the things going off
first.
EDUCATION
University of Toronto – B.Sc, Statistics and Economics
Expected 2021
CERTIFICATIONS
SQL Basics, Example Academy (Aug 2022; ID 1234); Spreadsheet Modelling, Example College
SKILLS
Languages: Python, SQL, R. Tools: Git, Power BI, Excel, dbt, Airflow, Looker, Tableau, and
spreadsheets
Sam Rivera
"""


def test_lines_cut_by_the_page_are_joined_again():
    d = heuristic(WRAPPED).data
    first, second = d["experience"]
    assert (first["title"], first["company"]) == ("DATA ANALYST (PART-TIME)", "HARBOUR FREIGHT")
    assert (first["start"], first["end"]) == ("June 2023", "")
    assert first["bullets"][0].endswith(
        "systems and matched them on order number, so dispatch stopped arguing about whose number was right."
    )
    assert first["bullets"][1].endswith("to SQL and Python scripts.")  # capital letter after the break
    assert first["bullets"][2].endswith("depots use in 2024 and later.")  # a number after the break
    # loose lines stay with the job instead of becoming one
    assert first["bullets"][3:] == [
        "12,400 rows cleaned | 3 systems joined | 40 drivers asked",
        "Figures are from internal dashboards.",
    ]
    assert (second["company"], second["title"]) == ("Globex Corporation", "Junior Analyst")
    assert len(second["bullets"]) == 1 and second["bullets"][0].endswith("teams every week.")


def test_a_list_of_projects_is_several_projects():
    d = heuristic(WRAPPED).data
    assert [(x["name"], x["url"]) for x in d["projects"]] == [
        ("BusTimes", "https://bustimes-example.app"),
        ("Pantry", ""),
    ]
    assert d["projects"][1]["bullets"] == [
        "Counts what is in the kitchen and says what to cook with the things going off first."
    ]
    assert d["skills"]["languages"] == ["Python", "SQL", "R"]
    assert "spreadsheets" in d["skills"]["tools"][-1] and "Sam Rivera" not in str(d["skills"])
    assert d["education"][0]["end"] == "2021"
    assert d["education"][0]["degree"] == "B.Sc, Statistics and Economics"
    assert d["certifications"] == [
        "SQL Basics, Example Academy (Aug 2022; ID 1234)",
        "Spreadsheet Modelling, Example College",
    ]


def test_unbulleted_projects_with_full_lines():
    full = "Built to find duplicate photos on an old laptop without sending a single one of them away."
    lines = ["Sam Rivera", "sam@example.com", "PROJECTS", f"PhotoSweep – {full}"]
    text = "\n".join([*lines, "Bus Times – Arrival times for buses in one page."])
    assert [x["name"] for x in heuristic(text).data["projects"]] == ["PhotoSweep", "Bus Times"]


def test_a_name_glued_to_the_next_line_is_cut_off():
    from offerhound import resume_import

    runs = [(22.0, "Sam Rivera"), (10.5, "Data analyst who likes maps"), (10.0, "sam@example.com")]
    glued = "Sam RiveraData analyst who likes maps\nsam@example.com"
    text = resume_import._split_name(glued, runs)
    assert text.splitlines()[:2] == ["Sam Rivera", "Data analyst who likes maps"]
    basics = heuristic(text).data["basics"]
    assert (basics["first_name"], basics["last_name"]) == ("Sam", "Rivera")
    assert basics["headline"] == "Data analyst who likes maps"
    # already on its own line, or nothing to go by: left alone
    assert resume_import._split_name("Sam Rivera\nData analyst", runs) == "Sam Rivera\nData analyst"
    assert resume_import._split_name("Sam Rivera", []) == "Sam Rivera"
