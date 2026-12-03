from offerhound import guard
from offerhound.answers import bank_answer, best_option, is_sensitive
from offerhound.render import resume_html
from offerhound.tailor import cover_letter, draft_answers, tailor, tailor_basic

SRC = "Ran the founder's LinkedIn end to end: wrote 77+ organic posts reaching 194,607 impressions in about 15 weeks"


def test_guard_numbers():
    assert guard.numbers("194,607 impressions, 77+ posts, 29% reach, 1.5k, 10 lakhs") >= {
        "194607",
        "77",
        "29%",
        "1.5k",
        "10lakh",
    }
    assert guard.check("Wrote 77+ posts that reached 194,607 impressions", SRC, SRC) == []
    problems = guard.check("Wrote 80 posts that reached 300K impressions", SRC, SRC)
    assert any("80" in p for p in problems) and any("300k" in p for p in problems)


def test_guard_catches_invented_tools_but_allows_rephrasing(profile):
    corpus = profile.corpus()
    ok = "Grew the founder's LinkedIn presence with 77+ organic posts and 194,607 impressions"
    assert guard.check(ok, SRC, corpus) == []
    bad = "Used HubSpot and Google Analytics to drive 77+ organic posts"
    problems = guard.check(bad, SRC, corpus)
    assert any("HubSpot" in p for p in problems)
    assert any("Google" in p for p in problems)


def test_guard_ignores_sentence_starts_and_months(profile):
    text = "Researched studios. Wrote outreach in Aug. Built lists with LinkedIn Sales Navigator."
    assert guard.check(text, text, profile.corpus()) == []


def test_tailor_basic_reorders_without_changing_words(profile):
    job = {
        "title": "Lead Generation Intern",
        "description": "Use Sales Navigator to research gaming studios, outreach",
    }
    t = tailor_basic(profile, job)
    assert not t.used_llm
    bullets = t.experience[0].bullets
    assert set(bullets) <= set(profile.experience[0].bullets)
    assert "Sales Navigator" in bullets[0]
    assert t.skills[0] in ("LinkedIn Sales Navigator",)


def test_tailor_llm_reverts_hallucinated_bullets(profile, fake_llm):
    reply = {
        "summary": "Growth strategist with 5 years of experience at Google.",
        "bullets": {
            "e0b0": "Drove 194,607 impressions via 77+ organic LinkedIn posts in about 15 weeks",
            "e0b1": "Built ICP lists of 500 gaming studios using HubSpot",
            "zzz": "made up id",
        },
        "order": ["e0b1", "e0b0"],
        "skills": ["Python", "Kubernetes", "LinkedIn Sales Navigator"],
    }
    t = tailor(profile, {"title": "Growth Intern", "description": "gaming"}, fake_llm(json_replies=[reply]))
    assert t.used_llm
    bullets = t.experience[0].bullets
    assert "Drove 194,607 impressions via 77+ organic LinkedIn posts in about 15 weeks" in bullets
    assert profile.experience[0].bullets[1] in bullets, "hallucinated bullet must revert to the original"
    assert not any("HubSpot" in b or "500" in b for b in bullets)
    assert t.summary == profile.basics.summary, "summary with invented facts must be replaced"
    assert "Kubernetes" not in t.skills and t.skills[0] == "Python"
    assert any("original wording" in w for w in t.warnings)
    assert any("Kubernetes" in w for w in t.warnings)

    # the app shows each change next to the original, including the ones it threw out
    by_after = {c["after"]: c for c in t.changes}
    ok = by_after["Drove 194,607 impressions via 77+ organic LinkedIn posts in about 15 weeks"]
    assert ok["before"] == profile.experience[0].bullets[0] and ok["kept"] == ""
    bad = by_after["Built ICP lists of 500 gaming studios using HubSpot"]
    assert bad["before"] == profile.experience[0].bullets[1] and bad["kept"]
    assert all(c["where"] for c in t.changes)


def test_tailor_llm_failure_falls_back(profile):
    class Broken:
        enabled = True

        def complete_json(self, *a, **k):
            raise ValueError("garbage")

    t = tailor(profile, {"title": "x", "description": "y"}, Broken())
    assert not t.used_llm and t.warnings


def test_resume_html_escapes_and_is_ats_friendly(profile):
    profile.experience[0].bullets[0] = "Wrote <script>alert(1)</script> posts"
    html = resume_html(profile, tailor_basic(profile, {"title": "", "description": ""}))
    assert "<script>alert" not in html and "&lt;script&gt;" in html
    assert "<table" not in html
    for heading in ("Summary", "Experience", "Education", "Skills"):
        assert f"<h2>{heading}</h2>" in html


def test_cover_letter_flags_invented_claims(profile, fake_llm):
    job = {"title": "Community Intern", "company": "KRAFTON India", "description": "BGMI esports community"}
    letter = "Hi,\n\nI'd love to grow the BGMI esports community at KRAFTON India. I have 3 years at Ubisoft."
    text, problems = cover_letter(profile, job, fake_llm(replies=[letter]))
    assert "Aarav Test" in text
    assert any("'3'" in p for p in problems) and any("Ubisoft" in p for p in problems)
    assert not any("KRAFTON" in p or "BGMI" in p for p in problems)


def test_answers_bank_and_sensitive(profile):
    assert bank_answer("First Name", profile)[0] == "Aarav"
    assert bank_answer("Email address *", profile)[0] == "aarav@example.com"
    assert bank_answer("LinkedIn Profile", profile)[0].startswith("https://linkedin.com")
    assert bank_answer("Will you now or in the future require sponsorship?", profile)[0] == "No"
    assert bank_answer("Are you legally authorized to work in India?", profile)[0].startswith("Yes")
    assert bank_answer("Why do you want to work in gaming?", profile)[1].startswith("answers.custom")
    assert bank_answer("Expected salary", profile) is None  # empty -> human
    for q in (
        "Gender",
        "What is your race/ethnicity?",
        "Veteran status",
        "Do you have a disability?",
        "Caste",
    ):
        assert is_sensitive(q) and bank_answer(q, profile) is None
    assert not is_sensitive("Average weekly hours available")


def test_best_option():
    assert best_option(["Select...", "Yes", "No"], "Yes, I'm authorized to work in India.") == "Yes"
    assert best_option(["Yes", "No"], "No") == "No"
    assert (
        best_option(["LinkedIn", "Company careers page", "Friend"], "Company careers page")
        == "Company careers page"
    )
    assert best_option([], "x") is None


def test_draft_answers(profile, fake_llm):
    qs = [
        {"label": "First Name", "type": "input_text", "required": True},
        {"label": "Gender", "type": "multi_value_single_select", "required": False},
        {"label": "Why this studio?", "type": "textarea", "required": True},
        {"label": "Resume/CV", "type": "input_file", "required": True},
    ]
    out = draft_answers(
        qs,
        profile,
        {"title": "x", "company": "Y", "description": ""},
        fake_llm(replies=["I research gaming studios and wrote 77+ posts for a gaming agency."]),
    )
    by = {a["label"]: a for a in out}
    assert by["First Name"]["answer"] == "Aarav"
    assert by["Gender"]["answer"] == "" and "sensitive" in by["Gender"]["source"]
    assert by["Why this studio?"]["source"].startswith("AI draft")
    assert by["Resume/CV"]["answer"] == ""


def test_todo_placeholders_never_leak(profile):
    profile.basics.email = "TODO"
    profile.basics.phone = "TODO +91 ..."
    profile.answers.start_date = "TODO e.g. Immediately"
    html = resume_html(profile, tailor_basic(profile, {"title": "", "description": ""}))
    assert "TODO" not in html
    assert bank_answer("Email", profile) is None
    assert bank_answer("When can you start?", profile) is None
    assert profile.todo_fields()


def test_quantified_bullets_rank_first(profile):
    from offerhound.tailor import rank_bullets

    ranks = rank_bullets(
        profile,
        {
            "title": "Growth Marketing Intern",
            "description": "Own LinkedIn and community growth. Sales Navigator a plus.",
        },
    )
    best = max(ranks, key=ranks.get)
    assert best == "e0b0", ranks  # the 194,607-impressions bullet
