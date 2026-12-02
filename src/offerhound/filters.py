"""Hard filters: cheap, deterministic, explainable. Every rejection has a reason."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from offerhound.config import Config
from offerhound.text import contains, fold, matches, phrase_pattern

# Regions/countries that, when a remote job is limited to them, exclude you
# unless one of your remote_regions_ok also appears.
_FOREIGN_REGIONS = [
    "us",
    "u.s.",
    "usa",
    "united states",
    "america",
    "americas",
    "north america",
    "canada",
    "latam",
    "latin america",
    "uk",
    "united kingdom",
    "england",
    "ireland",
    "europe",
    "eu",
    "emea",
    "germany",
    "france",
    "spain",
    "portugal",
    "netherlands",
    "poland",
    "sweden",
    "australia",
    "new zealand",
    "brazil",
    "mexico",
    "argentina",
    "japan",
    "korea",
    "singapore",
    "philippines",
    "israel",
    "turkey",
    "ukraine",
    "romania",
    "south africa",
    "est",
    "pst",
    "cet",
    "us time zones",
    "us timezone",
]
_SENIOR_LEVELS = {
    "senior",
    "mid-senior level",
    "director",
    "executive",
    "lead",
    "manager",
    "mid",
    "mid-level",
}
_JUNIOR_LEVELS = {"entry-level", "entry level", "entry", "internship", "intern", "junior", "graduate"}


def _wrong_seniority(levels: list[str], max_years: int) -> bool:
    """Board-provided seniority tags that clearly don't fit your experience level."""
    if max_years <= 2:
        return all(lv in _SENIOR_LEVELS for lv in levels)
    if max_years <= 4:
        return all(lv in _SENIOR_LEVELS - {"mid", "mid-level"} for lv in levels)
    if max_years >= 6:
        return all(lv in _JUNIOR_LEVELS for lv in levels)
    return False


_YEARS_RE = re.compile(
    r"(?:(?:minimum|min\.?|at least|over)\s+(?:of\s+)?)?"
    r"(\d{1,2})\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*(\d{1,2})\s*)?\+?\s*(?:years?|yrs?)"
    r"(?:\s+of)?(?:\s+\w+){0,4}?\s+experience",
    re.I,
)


@dataclass
class FilterResult:
    passed: bool
    reason: str = ""
    flags: list[str] = field(default_factory=list)


def min_years_required(description: str) -> int | None:
    """Smallest 'N years experience' requirement mentioned, if any."""
    found = []
    for m in _YEARS_RE.finditer(description or ""):
        try:
            n = int(m.group(1))
        except (TypeError, ValueError):
            continue
        if n <= 30:
            found.append(n)
    return min(found) if found else None


def _age_days(posted_at: str | None) -> float | None:
    if not posted_at:
        return None
    try:
        dt = datetime.fromisoformat(posted_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return (datetime.now(UTC) - dt).total_seconds() / 86400


def _split_locations(location: str) -> list[str]:
    parts = re.split(r"\s*(?:/|;|\||\bor\b)\s*", location)
    return [p for p in (x.strip() for x in parts) if p]


def check_location(job: dict[str, Any], cfg: Config) -> FilterResult:
    rules = cfg.search.location
    location = job.get("location") or ""
    restrictions = [str(r) for r in (job.get("extra") or {}).get("restrictions") or []]
    parts = _split_locations(location) or [""]
    reasons: list[str] = []
    flags: list[str] = []
    ok_regions = [*rules.remote_regions_ok, *rules.onsite]

    for part in parts:
        p = fold(part)
        is_remote = (
            bool(job.get("remote"))
            if len(parts) == 1 and job.get("remote") is not None
            else contains(p, "remote")
        )
        if not p and job.get("remote") is None:
            flags.append("location not stated")
            return FilterResult(True, flags=flags)
        if is_remote:
            if not rules.remote:
                reasons.append("remote roles are turned off in your config")
                continue
            scope = fold(" ".join([p.replace("remote", " "), *restrictions]))
            scope = re.sub(r"[()\-,:]", " ", scope).strip()
            if not scope or matches(scope, ok_regions) or matches(scope, ["worldwide", "anywhere", "global"]):
                if not scope:
                    flags.append("remote, eligibility not stated")
                return FilterResult(True, flags=flags)
            foreign = matches(scope, _FOREIGN_REGIONS)
            if foreign:
                reasons.append(
                    f"remote but limited to {foreign[0].upper() if len(foreign[0]) <= 3 else foreign[0].title()}"
                )
                continue
            flags.append(f"remote scope unclear: '{part}'")
            return FilterResult(True, flags=flags)
        if contains(p, "hybrid") and not rules.hybrid:
            reasons.append("hybrid roles are turned off in your config")
            continue
        if not rules.onsite:
            reasons.append(f"on-site in {part}")
            continue
        if matches(p, rules.onsite):
            return FilterResult(True, flags=flags)
        # A bare country ("India") usually means remote-in-country or city TBD.
        if p.strip(" ,.") in {fold(r) for r in rules.remote_regions_ok}:
            flags.append("only a country is listed, check the city")
            return FilterResult(True, flags=flags)
        reasons.append(f"on-site in {part}")
    return FilterResult(False, reason=reasons[0] if reasons else "location doesn't match")


def check(job: dict[str, Any], cfg: Config) -> FilterResult:
    s = cfg.search
    title = fold(job.get("title") or "")
    desc = job.get("description") or ""
    desc_f = fold(desc[:20000])

    age = _age_days(job.get("posted_at"))
    if age is not None and age > s.max_age_days:
        return FilterResult(False, f"posted {int(age)} days ago (max {s.max_age_days})")

    # Exceptions only cancel the words they cover: "community manager" is fine,
    # "Senior Community Manager" is still out because of "senior".
    title_for_exclusion = title
    for exc in s.exclude_title_exceptions:
        title_for_exclusion = phrase_pattern(exc).sub(" ", title_for_exclusion)
    bad_title = matches(title_for_exclusion, s.exclude_title)
    if bad_title:
        return FilterResult(False, f"title contains '{bad_title[0]}'")

    levels = [fold(x) for x in (job.get("extra") or {}).get("seniority") or []]
    level = fold((job.get("extra") or {}).get("level") or "")
    if level:
        levels.append(level)
    if levels and _wrong_seniority(levels, s.max_years_experience):
        return FilterResult(False, f"seniority: {', '.join(levels)}")

    title_hit = any(matches(title, t.title_keywords) for t in cfg.tracks)
    if not title_hit:
        generic_level = matches(title, s.level_keywords)
        desc_hits = max((len(matches(desc_f, t.title_keywords)) for t in cfg.tracks), default=0)
        if not (generic_level and desc_hits >= 2):
            return FilterResult(False, "title doesn't match any of your tracks")

    haystack = fold(f"{job.get('title', '')} {job.get('location', '')} {desc[:20000]}")
    rejected = matches(haystack, cfg.search.location.reject_phrases)
    if rejected:
        return FilterResult(False, f"says '{rejected[0]}'")

    loc = check_location(job, cfg)
    if not loc.passed:
        return loc

    years = min_years_required(desc)
    if years is not None and years > s.max_years_experience:
        return FilterResult(
            False, f"asks for {years}+ years experience (you set max {s.max_years_experience})"
        )

    return FilterResult(True, flags=loc.flags)
