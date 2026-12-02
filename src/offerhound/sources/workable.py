"""Workable public widget API (no auth).

Endpoint: https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from offerhound import http
from offerhound.models import Job
from offerhound.sources.base import first, iso_date
from offerhound.text import html_to_text

NAME = "workable"
API = "https://apply.workable.com/api/v1/widget/accounts"
URL_RE = re.compile(r"apply\.workable\.com/(?P<slug>[\w-]+)(?:/j/(?P<id>[0-9A-F]+))?", re.I)


def parse_job(item: dict[str, Any], slug: str, company: str) -> Job:
    locs = item.get("locations") or []
    loc_strs = []
    for loc in locs:
        if isinstance(loc, dict) and not loc.get("hidden"):
            loc_strs.append(
                ", ".join(x for x in (loc.get("city"), loc.get("region"), loc.get("country")) if x)
            )
    if not loc_strs:
        loc_strs.append(", ".join(x for x in (item.get("city"), item.get("state"), item.get("country")) if x))
    shortcode = str(item.get("shortcode") or item.get("code") or "")
    url = first(item.get("shortlink"), item.get("url"), f"https://apply.workable.com/{slug}/j/{shortcode}/")
    return Job(
        source=NAME,
        source_id=shortcode,
        company=company or slug,
        title=(item.get("title") or "").strip(),
        location=" / ".join(x for x in loc_strs if x),
        remote=bool(item["telecommuting"]) if "telecommuting" in item else None,
        url=url,
        apply_url=first(item.get("application_url"), f"{url.rstrip('/')}/apply"),
        description=html_to_text(item.get("description")),
        posted_at=iso_date(first(item.get("published_on"), item.get("created_at"))),
        employment_type=item.get("employment_type") or "",
        department=item.get("department") or "",
        board=slug,
        extra={"experience": item.get("experience") or ""},
    )


def parse(payload: dict[str, Any], slug: str, company: str = "") -> list[Job]:
    if not isinstance(payload, dict):
        return []
    name = company or payload.get("name") or slug
    return [parse_job(j, slug, name) for j in payload.get("jobs") or [] if j.get("title")]


def fetch(slug: str, company: str = "") -> list[Job]:
    return parse(http.get_json(f"{API}/{quote(slug)}?details=true"), slug, company)


def probe(slug: str) -> int | None:
    try:
        data = http.get_json(f"{API}/{quote(slug)}", retries=1)
    except (http.NotFound, http.HttpError):
        return None
    return len(data.get("jobs") or []) if isinstance(data, dict) and "jobs" in data else None


def fetch_one(slug: str, job_id: str, company: str = "") -> Job:
    for job in fetch(slug, company):
        if job.source_id.upper() == job_id.upper():
            return job
    raise http.NotFound(f"{API}/{slug}", 404, f"job {job_id} not on board (closed?)")
