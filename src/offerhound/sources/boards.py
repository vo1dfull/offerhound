"""Public remote-job boards with official JSON APIs.

Each board has terms we follow:
* Himalayas: free public API, max 20 jobs per request. Use their applicationLink.
* Remote OK: public API, link back to the Remote OK URL and credit them.
* Remotive: public API, jobs delayed 24h, don't poll often, credit + link back.

Refresh intervals live in pipeline.py so we never hammer anyone.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from offerhound import http
from offerhound.models import Job
from offerhound.sources.base import first, iso_date, looks_remote
from offerhound.text import html_to_text

# --------------------------------------------------------------------------- #
# Himalayas  https://himalayas.app/docs/remote-jobs-api
# --------------------------------------------------------------------------- #
HIMALAYAS_SEARCH = "https://himalayas.app/jobs/api/search"


def parse_himalayas(payload: dict[str, Any]) -> list[Job]:
    jobs = []
    for item in payload.get("jobs") or []:
        title = (item.get("title") or "").strip()
        guid = item.get("guid") or item.get("applicationLink") or ""
        if not title or not guid:
            continue
        restrictions = item.get("locationRestrictions") or []
        location = "Remote" + (f" ({', '.join(map(str, restrictions))})" if restrictions else " (Worldwide)")
        salary = ""
        if item.get("minSalary") or item.get("maxSalary"):
            salary = f"{item.get('currency') or ''} {item.get('minSalary') or '?'}-{item.get('maxSalary') or '?'}".strip()
        seniority = item.get("seniority") or []
        jobs.append(
            Job(
                source="himalayas",
                source_id=str(guid),
                company=item.get("companyName") or "",
                title=title,
                location=location,
                remote=True,
                url=guid if str(guid).startswith("http") else item.get("applicationLink", ""),
                apply_url=item.get("applicationLink") or guid,
                description=html_to_text(item.get("description")) or item.get("excerpt") or "",
                posted_at=iso_date(item.get("pubDate")),
                employment_type=item.get("employmentType") or "",
                salary=salary,
                attribution="via Himalayas",
                extra={"seniority": seniority, "restrictions": restrictions},
            )
        )
    return jobs


def fetch_himalayas(queries: list[str], country: str = "", max_pages: int = 2) -> list[Job]:
    out: dict[str, Job] = {}
    for q in queries or [""]:
        for page in range(1, max(1, max_pages) + 1):
            params: dict[str, Any] = {"page": page, "sort": "recent"}
            if q:
                params["q"] = q
            if country:
                params["country"] = country
            data = http.get_json(f"{HIMALAYAS_SEARCH}?{urlencode(params)}")
            batch = parse_himalayas(data if isinstance(data, dict) else {})
            for job in batch:
                out.setdefault(job.source_id, job)
            if len(batch) < 20:
                break
    return list(out.values())


# --------------------------------------------------------------------------- #
# Remote OK  https://remoteok.com/api
# --------------------------------------------------------------------------- #
REMOTEOK_API = "https://remoteok.com/api"


def parse_remoteok(payload: list[dict[str, Any]]) -> list[Job]:
    jobs = []
    for item in payload if isinstance(payload, list) else []:
        if "legal" in item or not item.get("id") or not item.get("position"):
            continue  # first element is the API's legal notice
        url = item.get("url") or f"https://remoteok.com/remote-jobs/{item['id']}"
        salary = ""
        if item.get("salary_min") or item.get("salary_max"):
            salary = f"USD {item.get('salary_min') or '?'}-{item.get('salary_max') or '?'}"
        jobs.append(
            Job(
                source="remoteok",
                source_id=str(item["id"]),
                company=item.get("company") or "",
                title=item["position"].strip(),
                location=item.get("location") or "Remote",
                remote=True,
                url=url,
                # Their terms ask for traffic back to Remote OK, so we send you via their page.
                apply_url=url,
                description=html_to_text(item.get("description")),
                posted_at=iso_date(first(item.get("epoch"), item.get("date"))),
                salary=salary,
                attribution="via Remote OK (remoteok.com)",
                extra={"tags": item.get("tags") or []},
            )
        )
    return jobs


def fetch_remoteok(tags: list[str]) -> list[Job]:
    out: dict[str, Job] = {}
    for tag in tags or [""]:
        url = REMOTEOK_API + (f"?{urlencode({'tags': tag})}" if tag else "")
        for job in parse_remoteok(http.get_json(url)):
            out.setdefault(job.source_id, job)
    return list(out.values())


# --------------------------------------------------------------------------- #
# Remotive  https://github.com/remotive-com/remote-jobs-api
# --------------------------------------------------------------------------- #
REMOTIVE_API = "https://remotive.com/api/remote-jobs"


def parse_remotive(payload: dict[str, Any]) -> list[Job]:
    jobs = []
    for item in payload.get("jobs") or [] if isinstance(payload, dict) else []:
        if not item.get("id") or not item.get("title"):
            continue
        loc = item.get("candidate_required_location") or "Remote"
        jobs.append(
            Job(
                source="remotive",
                source_id=str(item["id"]),
                company=item.get("company_name") or "",
                title=item["title"].strip(),
                location=f"Remote ({loc})" if "remote" not in loc.lower() else loc,
                remote=True,
                url=item.get("url") or "",
                apply_url=item.get("url") or "",
                description=html_to_text(item.get("description")),
                posted_at=iso_date(item.get("publication_date")),
                employment_type=item.get("job_type") or "",
                salary=item.get("salary") or "",
                attribution="via Remotive (remotive.com)",
                extra={"category": item.get("category") or "", "tags": item.get("tags") or []},
            )
        )
    return jobs


def fetch_remotive(categories: list[str]) -> list[Job]:
    out: dict[str, Job] = {}
    for cat in categories or [""]:
        url = REMOTIVE_API + (f"?{urlencode({'category': cat})}" if cat else "")
        for job in parse_remotive(http.get_json(url)):
            out.setdefault(job.source_id, job)
    return list(out.values())


__all__ = [
    "fetch_himalayas",
    "fetch_remoteok",
    "fetch_remotive",
    "parse_himalayas",
    "parse_remoteok",
    "parse_remotive",
    "looks_remote",
]
