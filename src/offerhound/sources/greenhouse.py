"""Greenhouse public Job Board API (no auth for reading).

Docs: https://developers.greenhouse.io/job-board.html
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from offerhound import http
from offerhound.models import Job
from offerhound.sources.base import first, iso_date, looks_remote
from offerhound.text import html_to_text

NAME = "greenhouse"
API = "https://boards-api.greenhouse.io/v1/boards"

URL_RE = re.compile(
    r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_app\?for=)?(?P<slug>[\w-]+)(?:/jobs/(?P<id>\d+))?",
    re.I,
)


def parse_job(item: dict[str, Any], slug: str, company: str) -> Job:
    loc = (item.get("location") or {}).get("name", "") or ""
    depts = ", ".join(d.get("name", "") for d in item.get("departments") or [] if d.get("name"))
    url = item.get("absolute_url") or f"https://job-boards.greenhouse.io/{slug}/jobs/{item['id']}"
    return Job(
        source=NAME,
        source_id=str(item["id"]),
        company=first(company, item.get("company_name"), slug),
        title=(item.get("title") or "").strip(),
        location=loc,
        remote=looks_remote(loc),
        url=url,
        apply_url=url,
        description=html_to_text(item.get("content")),
        posted_at=iso_date(first(item.get("first_published"), item.get("updated_at"))),
        department=depts,
        board=slug,
    )


def parse(payload: dict[str, Any], slug: str, company: str = "") -> list[Job]:
    return [parse_job(j, slug, company) for j in payload.get("jobs") or [] if j.get("id") and j.get("title")]


def fetch(slug: str, company: str = "") -> list[Job]:
    return parse(http.get_json(f"{API}/{quote(slug)}/jobs?content=true"), slug, company)


def probe(slug: str) -> int | None:
    try:
        data = http.get_json(f"{API}/{quote(slug)}/jobs", retries=1)
    except http.NotFound:
        return None
    return len(data.get("jobs") or []) if isinstance(data, dict) and "jobs" in data else None


def fetch_one(slug: str, job_id: str, company: str = "") -> Job:
    return parse_job(http.get_json(f"{API}/{quote(slug)}/jobs/{quote(job_id)}"), slug, company)


def questions(slug: str, job_id: str) -> list[dict[str, Any]]:
    """Custom application questions for a job (label, required, field type, options)."""
    data = http.get_json(f"{API}/{quote(slug)}/jobs/{quote(job_id)}?questions=true")
    out = []
    for q in data.get("questions") or []:
        fields = q.get("fields") or []
        f0 = fields[0] if fields else {}
        out.append(
            {
                "label": html_to_text(q.get("label") or ""),
                "required": bool(q.get("required")),
                "type": f0.get("type", ""),
                "name": f0.get("name", ""),
                "options": [v.get("label", "") for v in f0.get("values") or []],
            }
        )
    return out
