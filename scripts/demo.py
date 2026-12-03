"""Seed a fake hunt so you can poke at the dashboard (and take screenshots)
without your own data in the shot.

    python scripts/demo.py               # uses a temp folder
    python scripts/demo.py D:/oh-demo    # or pick an empty folder
    offerhound --home <folder> dashboard

Every company here is made up. Jobs go through the real filters and scoring,
so what you see is what offerhound would actually do with them.
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from offerhound import cli
from offerhound.config import load_config, load_profile, resolve_home
from offerhound.db import DB
from offerhound.models import Job
from offerhound.pipeline import Hunter

ROOT = Path(__file__).resolve().parent.parent
RESUME = ROOT / "tests" / "fixtures" / "resume_sample.txt"

BACKEND = """\
About the team
{company} runs on a handful of Go and Python services behind a REST API. You'll join a team of six
that owns billing, accounts and the public API.

What you'll do
- Build and ship backend features end to end, from schema to API to on-call
- Write clear tests (we use pytest and Go's testing package) and review your teammates' code
- Tune PostgreSQL queries and keep an eye on Redis and the job queue
- Deploy with Docker on AWS, and learn how the rest of the platform fits together

What we're looking for
- A CS degree or equivalent, plus an internship or real projects you can talk about
- Comfortable in Python or Go, and with SQL
- You like small pull requests and asking questions early

Nice to have
- Experience with message queues, Kubernetes or Terraform

We hire new grads every year and pair each one with a mentor for the first six months."""

DATA = """\
{company} helps operations teams understand their numbers without waiting on an analyst.

The role
- Build and maintain data pipelines in Python and SQL (Airflow, dbt)
- Model clean tables in PostgreSQL and our warehouse that the product reads from
- Work with product and support to answer real questions with data
- Write tests for pipelines and document what each table means

You might be a fit if
- You've written SQL for a class, internship or side project and enjoyed it
- You know Python well enough to read and fix a pipeline
- You care about getting numbers right

This is an early-career role. Training budget, mentorship and a 4-day onboarding included."""

FULLSTACK = """\
We're a small team at {company} building tools for independent clinics.

You'll work across a React front end and a Python API backed by PostgreSQL. Most weeks you'll
ship something customers notice. We deploy many times a day with Docker on AWS.

Requirements
- 0-2 years of experience, internships count
- JavaScript and Python, some SQL
- Git, code review, and writing tests are second nature or something you want to get good at

Perks: remote-first, home office budget, and a yearly team week."""

INFRA = """\
{company}'s platform team keeps 300 services healthy. As a junior SRE you'll learn on-call with a
buddy, automate the boring parts, and improve our deploy pipeline.

You'll work with Linux, Docker, Kubernetes, Terraform and AWS every day. Python or Go for tooling.

We want someone curious who reads error messages all the way through. An internship or homelab
counts as experience."""

SENIOR = """\
{company} is looking for an experienced engineer to lead the design of our core services.
You have 7+ years building distributed systems in Go or Java, have led projects across teams,
and mentor other engineers. Experience with Kafka, PostgreSQL and AWS required."""

OFF = """\
{company} is growing its go-to-market team. You'll own a book of mid-market accounts, run demos,
and work closely with marketing on pipeline. 2+ years of B2B sales experience."""


# company, title, location, remote, posted (days ago), description
# fmt: off
JOBS: list[tuple[str, str, str, bool | None, int, str]] = [
    ("Quillstack", "Software Engineer, New Grad (Backend)", "San Francisco, CA", False, 2, BACKEND),
    ("Tidewater Analytics", "Junior Data Engineer", "Remote - US", True, 1, DATA),
    ("Kitepath", "Backend Engineer I", "Seattle, WA", False, 4, BACKEND),
    ("Sparrowpay", "Associate Software Engineer, Payments", "Remote - US", True, 3, BACKEND),
    ("Brightforge", "Entry Level Full-Stack Developer", "Remote", True, 2, FULLSTACK),
    ("Basalt Data", "Data Analyst, Early Career", "Remote - US", True, 5, DATA),
    ("Copperleaf Health", "Software Engineer I, Platform", "San Francisco, CA", False, 9, BACKEND),
    ("Orbitly", "Junior Site Reliability Engineer", "Remote - US", True, 7, INFRA),
    ("Mossgrid", "Analytics Engineer (Entry Level)", "Remote", True, 3, DATA),
    ("Halcyon Robotics", "Software Engineer, New Grad", "Seattle, WA", False, 12, BACKEND),
    ("Lumen & Vale", "Graduate Software Developer", "Remote (Worldwide)", True, 8, FULLSTACK),
    ("Fernhill Games", "Junior Backend Engineer, Live Services", "Remote - US", True, 6, BACKEND),
    # these should all get filtered out, and say why
    ("Quillstack", "Senior Backend Engineer", "San Francisco, CA", False, 2, SENIOR),
    ("Kitepath", "Staff Software Engineer, Infrastructure", "Remote - US", True, 5, SENIOR),
    ("Sparrowpay", "Engineering Manager, Payments", "Remote - US", True, 4, SENIOR),
    ("Basalt Data", "Principal Data Engineer", "Remote - US", True, 10, SENIOR),
    ("Pinecrest Mobility", "Backend Engineer", "Seattle, WA", False, 64, BACKEND),
    ("Driftwood Studio", "Junior Developer", "London, UK", False, 3, FULLSTACK),
    ("Tidewater Analytics", "Account Executive, Mid-Market", "Remote - US", True, 2, OFF),
    ("Copperleaf Health", "Software Engineer", "Austin, TX", False, 6, BACKEND),
]
# fmt: on

# what happened after the hunt: (title, status, days ago, note)
HISTORY = [
    ("Junior Data Engineer", "applied", 9, "Applied through their site"),
    ("Backend Engineer I", "interviewing", 15, "Recruiter call booked"),
    ("Entry Level Full-Stack Developer", "shortlisted", 1, ""),
    ("Associate Software Engineer, Payments", "shortlisted", 1, ""),
    ("Graduate Software Developer", "applied", 33, ""),
]


# the bits a resume doesn't say, filled in the way you'd do it after `init`
FILL_IN = {
    "TODO City, Country": "San Francisco, CA, USA",
    "TODO e.g. Yes, I'm authorized to work in <country>.": "Yes, I'm authorized to work in the US.",
    "TODO e.g. No, I don't need sponsorship.": "No, I don't need sponsorship.",
    "TODO e.g. Two weeks after an offer": "Two weeks after an offer",
    "TODO e.g. None": "None",
    "TODO e.g. Open to relocating for the right role": "Open to relocating for the right role",
}


def main(argv: list[str]) -> int:
    home = Path(argv[0]) if argv else Path(tempfile.mkdtemp(prefix="offerhound-demo-"))
    marker = home / ".offerhound-demo"
    # init --force below overwrites the profile and config, so never run on a real hunt
    if home.is_dir() and any(home.iterdir()) and not marker.exists():
        print(f"{home} has files in it that this script didn't make. Use an empty folder.", file=sys.stderr)
        return 2
    home.mkdir(parents=True, exist_ok=True)
    marker.write_text("made by scripts/demo.py, safe to delete\n", encoding="utf-8")
    db_file = resolve_home(str(home)).db
    try:
        for leftover in (db_file, Path(f"{db_file}-wal"), Path(f"{db_file}-shm")):
            leftover.unlink(missing_ok=True)  # start over on a rerun
    except PermissionError:
        print("The demo database is in use. Stop the dashboard first, then rerun.", file=sys.stderr)
        return 2

    rc = cli.main(
        [
            "--home", str(home), "init", "--yes", "--force",
            "--roles", "software,data", "--level", "entry", "--region", "us",
            "--cities", "San Francisco, Seattle", "--resume", str(RESUME),
        ]
    )  # fmt: skip
    if rc:
        return rc

    paths = resolve_home(str(home))
    profile = paths.profile.read_text(encoding="utf-8")
    for todo, real in FILL_IN.items():
        profile = profile.replace(todo, real)
    paths.profile.write_text(profile, encoding="utf-8")
    cfg = load_config(paths.config)
    cfg.companies = []  # nothing to fetch, the jobs below are the whole world
    db = DB(paths.db)
    os.environ.pop("OFFERHOUND_API_KEY", None)  # keyword scoring only, no network
    hunter = Hunter(paths, cfg, load_profile(paths.profile), db, log=lambda m: None)

    now = datetime.now(UTC)
    jobs = []
    for i, (company, title, location, remote, days, template) in enumerate(JOBS):
        slug = company.lower().replace(" & ", "-").replace(" ", "-")
        jobs.append(
            Job(
                source="greenhouse",
                source_id=f"demo-{i}",
                board=slug,
                company=company,
                title=title,
                location=location,
                remote=remote,
                url=f"https://example.com/{slug}/jobs/{1000 + i}",
                # templates are wrapped for reading here; real postings are one line per paragraph
                description=re.sub(r"\n(?=[a-z])", " ", template.format(company=company)),
                posted_at=(now - timedelta(days=days)).date().isoformat(),
            )
        )
    db.upsert_jobs(jobs)
    rep = hunter.score()

    by_title = {j["title"]: j for j in db.jobs(limit=1000)}
    for title, status, days, note in HISTORY:
        job = by_title[title]
        db.set_status(job["id"], status, note)
        # pretend it happened a while ago so follow-ups and ghosting kick in
        when = (now - timedelta(days=days)).replace(microsecond=0).isoformat()
        applied = when if status in ("applied", "interviewing") else None
        with db.tx() as c:
            c.execute(
                "UPDATE jobs SET status_changed = ?, applied_at = ? WHERE id = ?", (when, applied, job["id"])
            )
    db.auto_ghost(cfg.apply.ghost_after_days)
    db.set_meta("last_run", (now - timedelta(hours=2)).replace(microsecond=0).isoformat())
    db.close()

    print(f"\n{len(rep.matched)} matches, {rep.filtered} filtered out, all from made-up companies.")
    print(f'Open it with:\n  offerhound --home "{home}" dashboard')
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
