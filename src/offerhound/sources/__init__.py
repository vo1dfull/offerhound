"""Source registry + helpers for importing a single job from any URL."""

from __future__ import annotations

import hashlib
import json
import re
from types import ModuleType
from typing import Any

from offerhound import http
from offerhound.models import Job
from offerhound.sources import ashby, greenhouse, lever, smartrecruiters, workable
from offerhound.sources.base import first, iso_date, looks_remote
from offerhound.text import html_to_text

ATS: dict[str, ModuleType] = {
    "greenhouse": greenhouse,
    "lever": lever,
    "ashby": ashby,
    "smartrecruiters": smartrecruiters,
    "workable": workable,
}


def detect_ats_url(url: str) -> tuple[str, str, str | None] | None:
    """Return (ats, slug, job_id) if the URL belongs to a supported ATS."""
    for name, mod in ATS.items():
        m = mod.URL_RE.search(url)
        if m:
            slug = m.group("slug")
            if name == "greenhouse" and slug in {"embed", "v1"}:
                continue
            return name, slug, m.groupdict().get("id")
    return None


_JSONLD_RE = re.compile(r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.S | re.I)


def _walk_jsonld(obj: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(obj, list):
        for x in obj:
            found += _walk_jsonld(x)
    elif isinstance(obj, dict):
        t = obj.get("@type")
        if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
            found.append(obj)
        for key in ("@graph", "mainEntity", "itemListElement"):
            if key in obj:
                found += _walk_jsonld(obj[key])
    return found


def parse_jsonld_job(page_html: str, url: str) -> Job | None:
    """Most job pages embed a schema.org JobPosting for Google. Use it."""
    for raw in _JSONLD_RE.findall(page_html):
        try:
            data = json.loads(raw.strip())
        except json.JSONDecodeError:
            continue
        for jp in _walk_jsonld(data):
            org = jp.get("hiringOrganization") or {}
            company = org.get("name", "") if isinstance(org, dict) else str(org)
            locs = jp.get("jobLocation") or []
            locs = locs if isinstance(locs, list) else [locs]
            loc_strs = []
            for loc in locs:
                addr = (loc or {}).get("address") or {} if isinstance(loc, dict) else {}
                if isinstance(addr, dict):
                    loc_strs.append(
                        ", ".join(
                            str(x)
                            for x in (
                                addr.get("addressLocality"),
                                addr.get("addressRegion"),
                                addr.get("addressCountry")
                                if isinstance(addr.get("addressCountry"), str)
                                else (addr.get("addressCountry") or {}).get("name"),
                            )
                            if x
                        )
                    )
            remote = jp.get("jobLocationType") == "TELECOMMUTE" or looks_remote(" ".join(loc_strs))
            title = (jp.get("title") or "").strip()
            if not title:
                continue
            return Job(
                source="manual",
                source_id=hashlib.sha1(url.encode(), usedforsecurity=False).hexdigest()[:16],
                company=company or "Unknown company",
                title=title,
                location=" / ".join(x for x in loc_strs if x) or ("Remote" if remote else ""),
                remote=bool(remote) if remote is not None else None,
                url=url,
                apply_url=first(jp.get("url"), url),
                description=html_to_text(jp.get("description")),
                posted_at=iso_date(jp.get("datePosted")),
                employment_type=str(jp.get("employmentType") or ""),
            )
    return None


def import_url(url: str) -> Job:
    """Turn any job URL into a Job. ATS URLs use the official API, others JSON-LD."""
    hit = detect_ats_url(url)
    if hit and hit[2]:
        ats, slug, job_id = hit
        return ATS[ats].fetch_one(slug, job_id)
    page = http.get_text(url, retries=1)
    job = parse_jsonld_job(page, url)
    if job is None:
        raise ValueError(
            "Couldn't read a job from that page (it may need a login or block bots). "
            "Paste the job description text instead: `offerhound add --text`."
        )
    return job


def manual_job(title: str, company: str, description: str, url: str = "", location: str = "") -> Job:
    seed = url or f"{company}|{title}|{description[:200]}"
    return Job(
        source="manual",
        source_id=hashlib.sha1(seed.encode(), usedforsecurity=False).hexdigest()[:16],
        company=company.strip() or "Unknown company",
        title=title.strip() or "Untitled role",
        location=location,
        remote=looks_remote(location, description[:500]),
        url=url,
        apply_url=url,
        description=description.strip(),
    )
