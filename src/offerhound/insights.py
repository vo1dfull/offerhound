"""What your matches keep asking for, compared with what your profile shows.

Plain counting, no AI: for every skill term we know (the role presets, your own
tracks and your skills), count how many of your matched jobs mention it, then sort
each one into

* missing:  not anywhere in your profile
* unproven: in your skills list, but no bullet or project shows you using it
* strong:   in your bullets or projects, and employers want it

The second group is usually the quickest win: you already have the skill, your
resume just doesn't prove it.
"""

from __future__ import annotations

from typing import Any

from offerhound.config import Config, Profile
from offerhound.presets import ROLES
from offerhound.text import contains, fold

# Too vague to act on even though they show up everywhere.
_VAGUE = {"api", "testing", "communication", "teamwork", "analytics", "data", "design", "content"}


def vocabulary(cfg: Config, profile: Profile) -> list[str]:
    terms: dict[str, str] = {}
    for role in ROLES.values():
        for t in role.description_keywords:
            terms.setdefault(fold(t), t)
    for track in cfg.tracks:
        for t in track.description_keywords:
            terms.setdefault(fold(t), t)
    for s in profile.all_skills():
        terms.setdefault(fold(s), s)
    return [t for k, t in terms.items() if k and k not in _VAGUE and len(k) > 1]


def skill_gaps(jobs: list[dict[str, Any]], cfg: Config, profile: Profile, top: int = 8) -> dict[str, Any]:
    descs = [fold(f"{j.get('title') or ''}\n{j.get('description') or ''}") for j in jobs]
    out: dict[str, Any] = {"jobs": len(descs), "missing": [], "unproven": [], "strong": []}
    if len(descs) < 3:
        return out  # too few to say anything honest

    shown = fold(
        "\n".join(
            [b for e in profile.experience for b in e.bullets]
            + [b for p in profile.projects for b in p.bullets]
            + [t for p in profile.projects for t in p.tech]
            + [profile.basics.summary, profile.basics.headline]
        )
    )
    listed = fold("\n".join(profile.all_skills() + profile.certifications))
    floor = max(2, round(0.15 * len(descs)))

    for term in vocabulary(cfg, profile):
        n = sum(contains(d, term) for d in descs)
        if n < floor:
            continue
        row = {"term": term, "count": n, "share": round(100 * n / len(descs))}
        if contains(shown, term):
            out["strong"].append(row)
        elif contains(listed, term):
            out["unproven"].append(row)
        else:
            out["missing"].append(row)

    for key in ("missing", "unproven", "strong"):
        out[key] = sorted(out[key], key=lambda r: (-r["count"], r["term"]))[:top]
    return out
