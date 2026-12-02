"""SmartRecruiters public Posting API (no auth). Paginated; descriptions fetched lazily.

Docs: https://developers.smartrecruiters.com/docs/posting-api
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from offerhound import http
from offerhound.models import Job
from offerhound.sources.base import iso_date
from offerhound.text import html_to_text

NAME = "smartrecruiters"
API = "https://api.smartrecruiters.com/v1/companies"
URL_RE = re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/(?P<slug>[\w-]+)(?:/(?P<id>\d+))?", re.I)
PAGE = 100
MAX_PAGES = 20


def _location(loc: dict[str, Any]) -> str:
    if loc.get("fullLocation"):
        return loc["fullLocation"]
    return ", ".join(x for x in (loc.get("city"), loc.get("region"), (loc.get("country") or "").upper()) if x)


def parse_item(item: dict[str, Any], slug: str, company: str) -> Job:
    loc = item.get("location") or {}
    comp = item.get("company") or {}
    return Job(
        source=NAME,
        source_id=str(item["id"]),
        company=company or comp.get("name") or slug,
        title=(item.get("name") or "").strip(),
        location=_location(loc),
        remote=bool(loc.get("remote")) if "remote" in loc else None,
        url=f"https://jobs.smartrecruiters.com/{slug}/{item['id']}",
        apply_url=f"https://jobs.smartrecruiters.com/{slug}/{item['id']}",
        posted_at=iso_date(item.get("releasedDate")),
        employment_type=(item.get("typeOfEmployment") or {}).get("label", ""),
        department=(item.get("department") or {}).get("label", ""),
        board=slug,
        needs_detail=True,
        extra={"level": (item.get("experienceLevel") or {}).get("label", "")},
    )


def parse(payload: dict[str, Any], slug: str, company: str = "") -> list[Job]:
    return [parse_item(i, slug, company) for i in payload.get("content") or [] if i.get("id")]


def fetch(slug: str, company: str = "") -> list[Job]:
    jobs: list[Job] = []
    for page in range(MAX_PAGES):
        data = http.get_json(f"{API}/{quote(slug)}/postings?limit={PAGE}&offset={page * PAGE}")
        batch = parse(data, slug, company)
        jobs += batch
        if len(batch) < PAGE or len(jobs) >= int(data.get("totalFound") or 0):
            break
    return jobs


def hydrate(job: Job) -> Job:
    data = http.get_json(f"{API}/{quote(job.board)}/postings/{quote(job.source_id)}")
    sections = ((data.get("jobAd") or {}).get("sections")) or {}
    parts = []
    for key in ("companyDescription", "jobDescription", "qualifications", "additionalInformation"):
        sec = sections.get(key) or {}
        if sec.get("text"):
            parts.append(f"{sec.get('title', '')}\n{html_to_text(sec['text'])}".strip())
    job.description = "\n\n".join(parts)
    job.apply_url = data.get("applyUrl") or job.apply_url
    job.url = data.get("postingUrl") or job.url
    job.needs_detail = False
    return job


def probe(slug: str) -> int | None:
    try:
        data = http.get_json(f"{API}/{quote(slug)}/postings?limit=1", retries=1)
    except http.NotFound:
        return None
    total = int(data.get("totalFound") or 0) if isinstance(data, dict) else 0
    # SmartRecruiters answers 200 with zero results for unknown companies, so an
    # empty board is indistinguishable from "doesn't exist": treat it as a miss.
    return total or None


def fetch_one(slug: str, job_id: str, company: str = "") -> Job:
    stub = Job(
        source=NAME, source_id=job_id, company=company or slug, title="", board=slug, needs_detail=True
    )
    data = http.get_json(f"{API}/{quote(slug)}/postings/{quote(job_id)}")
    stub.title = data.get("name", "")
    stub.location = _location(data.get("location") or {})
    stub.company = company or (data.get("company") or {}).get("name") or slug
    stub.url = stub.apply_url = f"https://jobs.smartrecruiters.com/{slug}/{job_id}"
    return hydrate(stub)
