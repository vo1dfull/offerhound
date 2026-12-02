from conftest import load_fixture

from offerhound import sources
from offerhound.sources import ashby, boards, greenhouse, lever, smartrecruiters, workable


def test_greenhouse_parse_unescapes_html():
    jobs = greenhouse.parse(load_fixture("greenhouse.json"), "kraftonindia", "KRAFTON India")
    assert len(jobs) == 4
    j = jobs[0]
    assert j.source == "greenhouse" and j.source_id == "8146951002"
    assert j.company == "KRAFTON India"
    assert j.remote is True
    assert "BGMI esports community" in j.description
    assert "<" not in j.description and "&lt;" not in j.description
    assert "- Plan a content calendar" in j.description
    assert j.posted_at and j.posted_at.endswith("+00:00")
    assert j.apply_url.startswith("https://job-boards.greenhouse.io/")


def test_lever_parse_lists_and_workplace():
    jobs = lever.parse(load_fixture("lever.json"), "dreamsports", "Dream Sports")
    assert [j.title for j in jobs] == ["Game Community Associate (Intern)", "Backend Engineer"]
    intern, backend = jobs
    assert intern.remote is None  # hybrid -> not remote, location decides
    assert "Run our Discord community" in intern.description
    assert intern.apply_url.endswith("/apply")
    assert intern.employment_type == "Internship"
    assert backend.remote is True


def test_ashby_skips_unlisted_and_reads_comp():
    jobs = ashby.parse(load_fixture("ashby.json"), "examplegames", "Example Games")
    assert len(jobs) == 1
    j = jobs[0]
    assert j.remote is True and "India" in j.location
    assert j.salary == "INR 25K - 35K per month"
    assert "Sales Navigator" in j.description


def test_smartrecruiters_lazy_detail(monkeypatch):
    jobs = smartrecruiters.parse(load_fixture("smartrecruiters_list.json"), "Ubisoft2")
    assert len(jobs) == 1 and jobs[0].needs_detail and jobs[0].description == ""
    assert jobs[0].company == "Ubisoft"
    monkeypatch.setattr(
        "offerhound.http.get_json", lambda url, **kw: load_fixture("smartrecruiters_detail.json")
    )
    j = smartrecruiters.hydrate(jobs[0])
    assert "Create social content" in j.description and "Gaming culture fluency" in j.description
    assert not j.needs_detail
    assert "oga=true" in j.apply_url


def test_workable_parse():
    jobs = workable.parse(load_fixture("workable.json"), "tentworks")
    assert len(jobs) == 1
    j = jobs[0]
    assert j.company == "Tentworks Interactive"
    assert j.remote is True
    assert j.location == "Bengaluru, Karnataka, India"
    assert j.apply_url.endswith("/apply")


def test_boards_parse_and_attribution():
    h = boards.parse_himalayas(load_fixture("himalayas.json"))
    assert len(h) == 2 and h[0].attribution == "via Himalayas"
    assert h[0].extra["restrictions"] == ["India", "Philippines"]
    assert h[0].apply_url.endswith("/apply")

    r = boards.parse_remoteok(load_fixture("remoteok.json"))
    assert len(r) == 1, "the legal notice element must be skipped"
    assert "Remote OK" in r[0].attribution
    assert r[0].apply_url == r[0].url  # link back to Remote OK, per their terms

    rv = boards.parse_remotive(load_fixture("remotive.json"))
    assert rv[0].location == "Remote (USA Only)"


def test_parsers_tolerate_garbage():
    assert greenhouse.parse({}, "x") == []
    assert lever.parse({"error": "nope"}, "x") == []
    assert ashby.parse([], "x") == []
    assert workable.parse("bad", "x") == []
    assert boards.parse_remoteok({"not": "a list"}) == []
    assert boards.parse_himalayas({"jobs": [{"title": ""}]}) == []


def test_detect_ats_url():
    assert sources.detect_ats_url("https://job-boards.greenhouse.io/kraftonindia/jobs/8146951002") == (
        "greenhouse",
        "kraftonindia",
        "8146951002",
    )
    assert sources.detect_ats_url("https://boards.greenhouse.io/stripe") == ("greenhouse", "stripe", None)
    assert sources.detect_ats_url(
        "https://jobs.lever.co/dreamsports/c8583267-3f16-4999-9669-433b5a933f8b/apply"
    )[:2] == ("lever", "dreamsports")
    assert (
        sources.detect_ats_url("https://jobs.ashbyhq.com/Linear/7458d4e9-da2e-47bd-98cb-adfda43d42b2")[0]
        == "ashby"
    )
    assert sources.detect_ats_url("https://apply.workable.com/huggingface/j/81B46579FE/")[1:] == (
        "huggingface",
        "81B46579FE",
    )
    assert (
        sources.detect_ats_url("https://jobs.smartrecruiters.com/Ubisoft2/744000147564650")[0]
        == "smartrecruiters"
    )
    assert sources.detect_ats_url("https://www.linkedin.com/jobs/view/123") is None


def test_jsonld_import():
    page = """<html><head><script type="application/ld+json">
    {"@context": "https://schema.org", "@graph": [{"@type": "Organization", "name": "X"},
     {"@type": "JobPosting", "title": "Esports Content Intern", "datePosted": "2026-11-20",
      "description": "<p>Make TikToks about Valorant.</p>",
      "hiringOrganization": {"@type": "Organization", "name": "Rooter"},
      "jobLocation": {"@type": "Place", "address": {"addressLocality": "Noida", "addressCountry": "IN"}},
      "employmentType": "INTERN"}]}
    </script></head></html>"""
    job = sources.parse_jsonld_job(page, "https://example.com/jobs/1")
    assert job is not None
    assert job.title == "Esports Content Intern" and job.company == "Rooter"
    assert job.location == "Noida, IN"
    assert "Valorant" in job.description
    assert sources.parse_jsonld_job("<html>no data</html>", "https://x.y") is None


def test_manual_job_is_stable():
    a = sources.manual_job("Intern", "Co", "desc", "https://x.y/1")
    b = sources.manual_job("Intern", "Co", "desc", "https://x.y/1")
    assert a.id == b.id and a.source == "manual"
