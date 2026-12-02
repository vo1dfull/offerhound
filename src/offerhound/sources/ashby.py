"""Ashby public Job Posting API (no auth).

Docs: https://developers.ashbyhq.com/docs/public-job-posting-api
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from offerhound import http
from offerhound.models import Job
from offerhound.sources.base import first, iso_date, looks_remote
from offerhound.text import html_to_text

NAME = "ashby"
API = "https://api.ashbyhq.com/posting-api/job-board"
URL_RE = re.compile(r"jobs\.ashbyhq\.com/(?P<slug>[\w.%-]+)(?:/(?P<id>[0-9a-f-]{36}))?", re.I)


def parse_job(item: dict[str, Any], slug: str, company: str) -> Job:
    locs = [item.get("location") or ""]
    locs += [s.get("location", "") for s in item.get("secondaryLocations") or [] if isinstance(s, dict)]
    location = " / ".join(x for x in locs if x)
    workplace = (item.get("workplaceType") or "").lower()
    remote = item.get("isRemote")
    if remote is None:
        remote = True if workplace == "remote" else looks_remote(location)
    comp = item.get("compensation") or {}
    return Job(
        source=NAME,
        source_id=str(item["id"]),
        company=company or slug,
        title=(item.get("title") or "").strip(),
        location=location,
        remote=bool(remote) if remote is not None else None,
        url=item.get("jobUrl") or f"https://jobs.ashbyhq.com/{slug}/{item['id']}",
        apply_url=item.get("applyUrl") or item.get("jobUrl") or "",
        description=item.get("descriptionPlain") or html_to_text(item.get("descriptionHtml")),
        posted_at=iso_date(item.get("publishedAt")),
        employment_type=item.get("employmentType") or "",
        department=first(item.get("department"), item.get("team"), ""),
        salary=comp.get("compensationTierSummary") or comp.get("scrapeableCompensationSalarySummary") or "",
        board=slug,
        extra={"workplace": workplace} if workplace else {},
    )


def parse(payload: dict[str, Any], slug: str, company: str = "") -> list[Job]:
    jobs = payload.get("jobs") or [] if isinstance(payload, dict) else []
    return [parse_job(j, slug, company) for j in jobs if j.get("id") and j.get("isListed", True)]


def fetch(slug: str, company: str = "") -> list[Job]:
    return parse(http.get_json(f"{API}/{quote(slug)}?includeCompensation=true"), slug, company)


def probe(slug: str) -> int | None:
    try:
        data = http.get_json(f"{API}/{quote(slug)}", retries=1)
    except (http.NotFound, http.HttpError):
        return None
    return len(data.get("jobs") or []) if isinstance(data, dict) and "jobs" in data else None


def fetch_one(slug: str, job_id: str, company: str = "") -> Job:
    for job in fetch(slug, company):
        if job.source_id == job_id:
            return job
    raise http.NotFound(f"{API}/{slug}", 404, f"job {job_id} not on board (closed?)")
