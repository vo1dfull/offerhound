"""Find which ATS a company uses, given only its name.

Most companies' careers pages are powered by one of a handful of ATS platforms,
each with a public, documented job API keyed by a slug. We generate likely
slugs from the company name and probe each platform. Results are cached.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from offerhound.sources import ATS
from offerhound.text import fold

PROBE_ORDER = ("greenhouse", "lever", "ashby", "workable", "smartrecruiters")
_SUFFIXES = (
    "games",
    "game",
    "studios",
    "studio",
    "interactive",
    "entertainment",
    "gaming",
    "technologies",
    "technology",
    "labs",
    "inc",
    "india",
    "careers",
    "jobs",
    "hq",
)


@dataclass
class Hit:
    ats: str
    slug: str
    jobs: int


def slug_candidates(name: str) -> list[str]:
    base = re.sub(r"[^a-z0-9 ]+", " ", fold(name)).split()
    if not base:
        return []
    cands: list[str] = []

    def add(s: str) -> None:
        if s and s not in cands:
            cands.append(s)

    add("".join(base))
    add("-".join(base))
    stripped = [w for w in base if w not in _SUFFIXES] or base
    add("".join(stripped))
    add("-".join(stripped))
    for suffix in ("careers", "jobs", "hq"):
        add("".join(stripped) + suffix)
    if len(stripped) > 1:
        add(stripped[0])
    return cands[:8]


def discover(
    name: str,
    extra_slugs: list[str] | None = None,
    probe: Callable[[str, str], int | None] | None = None,
) -> list[Hit]:
    """Return every (ats, slug) combo that exists for this company, best first."""
    probe = probe or (lambda ats, slug: ATS[ats].probe(slug))
    slugs = list(dict.fromkeys([*(extra_slugs or []), *slug_candidates(name)]))
    combos = [(ats, s) for ats in PROBE_ORDER for s in slugs]

    def run(combo: tuple[str, str]) -> Hit | None:
        ats, slug = combo
        try:
            n = probe(ats, slug)
        except Exception:
            return None
        return Hit(ats, slug, n) if n is not None else None

    with ThreadPoolExecutor(max_workers=6) as pool:
        hits = [h for h in pool.map(run, combos) if h]
    # Prefer boards with jobs, then the order slugs were generated (most literal first).
    order = {s: i for i, s in enumerate(slugs)}
    hits.sort(key=lambda h: (h.jobs == 0, order.get(h.slug, 99), PROBE_ORDER.index(h.ats)))
    return hits
