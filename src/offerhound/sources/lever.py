"""Lever public Postings API (no auth for reading). EU-hosted accounts are tried too.

Docs: https://github.com/lever/postings-api
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from offerhound import http
from offerhound.models import Job
from offerhound.sources.base import first, iso_date, looks_remote
from offerhound.text import html_to_text

NAME = "lever"
HOSTS = ("https://api.lever.co/v0/postings", "https://api.eu.lever.co/v0/postings")
URL_RE = re.compile(r"jobs(?:\.eu)?\.lever\.co/(?P<slug>[\w.-]+)(?:/(?P<id>[0-9a-f-]{36}))?", re.I)


def parse_job(item: dict[str, Any], slug: str, company: str) -> Job:
    cats = item.get("categories") or {}
    loc = cats.get("location") or ", ".join(cats.get("allLocations") or []) or ""
    workplace = item.get("workplaceType") or ""
    remote = (
        True if workplace == "remote" else False if workplace in ("on-site", "onsite") else looks_remote(loc)
    )
    desc_parts = [item.get("descriptionPlain") or html_to_text(item.get("description"))]
    for block in item.get("lists") or []:
        desc_parts.append(f"{block.get('text', '')}\n{html_to_text(block.get('content'))}")
    desc_parts.append(item.get("additionalPlain") or html_to_text(item.get("additional")))
    salary = ""
    sr = item.get("salaryRange") or {}
    if sr.get("min") or sr.get("max"):
        salary = f"{sr.get('currency', '')} {sr.get('min', '?')}-{sr.get('max', '?')} {sr.get('interval', '')}".strip()
    return Job(
        source=NAME,
        source_id=str(item["id"]),
        company=company or slug,
        title=(item.get("text") or "").strip(),
        location=loc,
        remote=remote,
        url=item.get("hostedUrl") or "",
        apply_url=item.get("applyUrl") or item.get("hostedUrl") or "",
        description="\n\n".join(p for p in desc_parts if p).strip(),
        posted_at=iso_date(item.get("createdAt")),
        employment_type=cats.get("commitment") or "",
        department=first(cats.get("team"), cats.get("department"), ""),
        salary=salary,
        board=slug,
        extra={"workplace": workplace} if workplace else {},
    )


def parse(payload: list[dict[str, Any]], slug: str, company: str = "") -> list[Job]:
    if not isinstance(payload, list):
        return []
    return [parse_job(j, slug, company) for j in payload if j.get("id") and j.get("text")]


def _get(path: str) -> Any:
    last: Exception | None = None
    for host in HOSTS:
        try:
            return http.get_json(f"{host}/{path}")
        except http.NotFound as e:
            last = e
    raise last or http.NotFound(path, 404, "not found")


def fetch(slug: str, company: str = "") -> list[Job]:
    return parse(_get(f"{quote(slug)}?mode=json"), slug, company)


def probe(slug: str) -> int | None:
    try:
        data = _get(f"{quote(slug)}?mode=json&limit=1")
    except http.NotFound:
        return None
    return len(data) if isinstance(data, list) else None


def fetch_one(slug: str, job_id: str, company: str = "") -> Job:
    return parse_job(_get(f"{quote(slug)}/{quote(job_id)}?mode=json"), slug, company)
