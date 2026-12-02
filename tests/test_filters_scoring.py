from datetime import UTC, datetime, timedelta

from conftest import load_fixture

from offerhound import filters, scoring
from offerhound.sources import boards, greenhouse, lever
from offerhound.text import contains, fold, html_to_text


def job(**kw):
    base = {
        "title": "Community Intern",
        "company": "Co",
        "location": "Remote",
        "remote": True,
        "description": "gaming community on discord",
        "posted_at": datetime.now(UTC).isoformat(),
        "extra": {},
    }
    base.update(kw)
    return base


def test_phrase_matching_respects_word_boundaries():
    assert contains(fold("Head of UA"), "ua")
    assert not contains(fold("quality assurance"), "ua")
    assert contains(fold("Sr. Engineer"), "sr")
    assert not contains(fold("Growth Strategist"), "sr")
    assert contains(fold("social   media\nmanager"), "social media")


def test_html_to_text_handles_scripts_and_malformed():
    assert html_to_text("<p>Hi<script>alert(1)</script> there</p>") == "Hi there"
    assert "x" in html_to_text("<div><p>x")
    assert html_to_text(None) == ""


def test_years_parser():
    assert filters.min_years_required("0-1 years of experience") == 0
    assert filters.min_years_required("We need 3+ years of relevant work experience.") == 3
    assert filters.min_years_required("minimum of 2 years professional experience") == 2
    assert filters.min_years_required("We are a 5 year old company") is None


def test_location_rules(cfg):
    ok = lambda **kw: filters.check_location(job(**kw), cfg).passed  # noqa: E731
    assert ok(location="Remote - India")
    assert ok(location="Remote (Worldwide)")
    assert ok(location="Remote", remote=True)
    assert not ok(location="Remote - US", remote=True)
    assert not ok(location="Remote, Europe", remote=True)
    assert ok(location="Noida, Uttar Pradesh", remote=False)
    assert ok(location="Gurugram", remote=None)
    assert not ok(location="Bengaluru", remote=False)
    assert ok(location="Bengaluru / Remote - India", remote=None)
    assert ok(location="India", remote=None)  # country only: allowed, flagged
    r = filters.check_location(
        job(location="Remote", remote=True, extra={"restrictions": ["United States"]}), cfg
    )
    assert not r.passed and "United States" in r.reason


def test_hard_filters(cfg):
    assert filters.check(job(), cfg).passed
    assert "senior" in filters.check(job(title="Senior Community Manager"), cfg).reason
    assert filters.check(job(title="Community Manager"), cfg).passed  # exception list
    assert filters.check(job(title="Lead Generation Intern"), cfg).passed
    assert "track" in filters.check(job(title="Accountant"), cfg).reason
    old = (datetime.now(UTC) - timedelta(days=60)).isoformat()
    assert "days ago" in filters.check(job(posted_at=old), cfg).reason
    assert "3+ years" in filters.check(job(description="3+ years of experience in gaming"), cfg).reason
    r = filters.check(job(description="Must be located in the United States."), cfg)
    assert not r.passed and "united states" in r.reason
    assert "seniority" in filters.check(job(extra={"seniority": ["Senior"]}), cfg).reason
    # generic "Summer Intern" title passes when the description is clearly in a track
    assert filters.check(
        job(title="Summer Intern 2027", description="marketing and community work, content too"), cfg
    ).passed


def test_fixture_jobs_filter_as_expected(cfg):
    gh = [
        j.to_dict()
        for j in greenhouse.parse(load_fixture("greenhouse.json"), "kraftonindia", "KRAFTON India")
    ]
    results = {j["title"]: filters.check(j, cfg) for j in gh}
    assert results["Community & Social Media Intern"].passed
    assert not results["Senior Brand Manager"].passed
    assert results["Security Analyst Intern (Anti-Cheat)"].passed  # Noida
    assert not results["Content Marketing Intern"].passed  # 90 days old

    lv = [j.to_dict() for j in lever.parse(load_fixture("lever.json"), "dreamsports", "Dream Sports")]
    assert filters.check(lv[0], cfg).passed  # Gurugram hybrid
    assert not filters.check(lv[1], cfg).passed  # Remote - US

    rv = [j.to_dict() for j in boards.parse_remotive(load_fixture("remotive.json"))]
    assert not filters.check(rv[0], cfg).passed  # USA only


def test_keyword_score_prefers_primary_track_and_industry(cfg, profile):
    gaming = scoring.keyword_score(
        job(
            title="Community & Social Media Intern",
            description="esports discord youtube engagement analytics content calendar",
        ),
        cfg,
        profile,
    )
    security = scoring.keyword_score(
        job(title="Security Intern", description="python linux threat intelligence"), cfg, profile
    )
    unrelated = scoring.keyword_score(job(title="Office Assistant", description="filing"), cfg, profile)
    assert gaming.score > security.score > unrelated.score
    assert gaming.track == "Gaming growth & content"
    assert any("industry" in r for r in gaming.reasons)
    listed = scoring.keyword_score(job(company="KRAFTON India", title="Community Intern"), cfg, profile)
    assert any("KRAFTON India is on your industry list" in r for r in listed.reasons)
    assert any("intern" in r for r in gaming.reasons)
    assert 0 <= unrelated.score <= 100 and gaming.score <= 100


def test_skills_bonus(cfg, profile):
    s = scoring.keyword_score(
        job(description="We use LinkedIn Sales Navigator and Python daily, gaming"), cfg, profile
    )
    assert any("your skills" in r for r in s.reasons)


def test_llm_score_parsing(profile, fake_llm):
    llm = fake_llm(json_replies=[{"score": "82", "why": ["fits"], "red_flags": ["needs Hindi"]}])
    score, why, flags = scoring.llm_score(job(), profile, llm)
    assert score == 82 and why == ["fits"] and flags == ["needs Hindi"]
    llm = fake_llm(json_replies=[{"score": 140}])
    assert scoring.llm_score(job(), profile, llm)[0] == 100


def test_combine():
    assert scoring.combine(60, None) == 60
    assert scoring.combine(40, 90) == round(0.35 * 40 + 0.65 * 90)
