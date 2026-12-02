"""Scoring: a transparent keyword score (always) + an optional LLM fit score.

The keyword score works with zero setup and explains itself. The LLM score
reads the job like a recruiter would and catches what keywords can't
("requires fluent Japanese", "this is actually a sales role").
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from offerhound.config import Config, Profile
from offerhound.llm import LLM, LLMError
from offerhound.text import fold, matches, truncate


@dataclass
class Score:
    score: int
    track: str
    reasons: list[str] = field(default_factory=list)


def keyword_score(job: dict[str, Any], cfg: Config, profile: Profile | None = None) -> Score:
    title = fold(job.get("title") or "")
    desc = fold((job.get("description") or "")[:20000])
    company = fold(job.get("company") or "")

    best = Score(0, "", [])
    for track in cfg.tracks:
        t_hits = matches(title, track.title_keywords)
        d_hits = matches(desc, track.description_keywords)
        # Calibrated so that 90+ is rare: title hit 40, description up to 25,
        # then small bonuses. A perfect, in-industry, entry-level match lands ~85-95.
        if t_hits:
            base = 40
        elif len(matches(desc, track.title_keywords)) >= 2:
            base = 20
        else:
            base = 0
        base += min(25, 5 * len(d_hits))
        weighted = round(base * track.weight)
        if weighted > best.score:
            reasons = []
            if t_hits:
                reasons.append(f"title matches '{t_hits[0]}' ({track.name})")
            if d_hits:
                reasons.append("mentions " + ", ".join(d_hits[:6]))
            best = Score(weighted, track.name, reasons)

    total = best.score
    reasons = list(best.reasons)

    level_hits = matches(title, cfg.search.level_keywords)
    if level_hits:
        total += cfg.scoring.level_bonus
        reasons.append(f"{level_hits[0]}-level role (+{cfg.scoring.level_bonus})")

    industry_company = any(
        c.industry and fold(c.name) and (fold(c.name) in company or company in fold(c.name))
        for c in cfg.companies
    )
    ind_title = matches(title, cfg.scoring.industry_keywords)
    ind_desc = matches(desc, cfg.scoring.industry_keywords)
    if industry_company or ind_title or len(ind_desc) >= 2:
        total += cfg.scoring.industry_bonus
        if industry_company:
            reasons.append(f"{job.get('company')} is on your industry list (+{cfg.scoring.industry_bonus})")
        else:
            reasons.append(
                f"in your industry: {', '.join((ind_title or ind_desc)[:3])} (+{cfg.scoring.industry_bonus})"
            )

    if profile is not None and cfg.scoring.skills_bonus_max:
        skills = matches(desc, profile.all_skills())
        if skills:
            bonus = min(cfg.scoring.skills_bonus_max, 2 * len(skills))
            total += bonus
            reasons.append(f"your skills mentioned: {', '.join(skills[:5])} (+{bonus})")

    return Score(max(0, min(100, total)), best.track, reasons)


# --------------------------------------------------------------------------- #
# LLM fit score
# --------------------------------------------------------------------------- #

SCORE_SYSTEM = """You are a blunt, accurate recruiter screening a job for ONE specific candidate.
Judge real fit, not keyword overlap. Consider: level (is this realistic for them right now?),
must-have requirements they clearly lack, location/work-authorization blockers, and whether
the actual day-to-day matches what they want.

Reply with ONLY a JSON object:
{"score": <0-100>, "verdict": "strong" | "possible" | "weak",
 "why": [<= 3 short reasons it fits],
 "red_flags": [<= 3 short concrete blockers or concerns, empty if none]}

Scoring guide: 80+ apply today, 60-79 worth a shot, 40-59 long shot, <40 skip.
Never invent facts about the candidate."""


def profile_brief(profile: Profile, limit: int = 3500) -> str:
    b = profile.basics
    lines = [f"Name: {b.full_name}", f"Location: {b.location}", f"Headline: {b.headline}"]
    if b.summary:
        lines.append(f"Summary: {b.summary}")
    for e in profile.experience:
        lines.append(f"- {e.title} @ {e.company} ({e.start} - {e.end or 'present'})")
        lines += [f"    * {x}" for x in e.bullets[:4]]
    for ed in profile.education:
        lines.append(f"Education: {ed.degree} @ {ed.school} ({ed.start}-{ed.end})")
    for p in profile.projects[:4]:
        lines.append(f"Project: {p.name}: {'; '.join(p.bullets[:2])}")
    if profile.all_skills():
        lines.append("Skills: " + ", ".join(profile.all_skills()))
    if profile.answers.work_authorization:
        lines.append(f"Work authorization: {profile.answers.work_authorization}")
    return truncate("\n".join(lines), limit)


def job_brief(job: dict[str, Any], limit: int = 6000) -> str:
    return truncate(
        f"Title: {job.get('title')}\nCompany: {job.get('company')}\nLocation: {job.get('location')}"
        f"\nType: {job.get('employment_type') or 'n/a'}\n\n{job.get('description') or '(no description)'}",
        limit,
    )


def llm_score(job: dict[str, Any], profile: Profile, llm: LLM) -> tuple[int, list[str], list[str]]:
    user = f"CANDIDATE\n{profile_brief(profile)}\n\nJOB\n{job_brief(job)}"
    data = llm.complete_json(SCORE_SYSTEM, user, max_tokens=500)
    try:
        score = int(round(float(data.get("score", 0))))
    except (TypeError, ValueError):
        raise LLMError(f"LLM returned a non-numeric score: {data.get('score')!r}") from None
    why = [str(x)[:200] for x in (data.get("why") or [])][:3]
    flags = [str(x)[:200] for x in (data.get("red_flags") or [])][:3]
    return max(0, min(100, score)), why, flags


def combine(keyword: int, llm: int | None) -> int:
    if llm is None:
        return keyword
    return round(0.35 * keyword + 0.65 * llm)


def profile_fingerprint(profile: Profile) -> str:
    return hashlib.sha1(profile.corpus().encode(), usedforsecurity=False).hexdigest()[:10]
