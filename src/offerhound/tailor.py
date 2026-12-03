"""Resume tailoring, cover letters and application answers.

Philosophy: the AI may *choose* and *rephrase* your real facts. It may never
add new ones. Everything it writes goes through guard.check().
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from offerhound import guard
from offerhound.answers import bank_answer, is_sensitive
from offerhound.config import Profile
from offerhound.llm import LLM, LLMError
from offerhound.scoring import job_brief
from offerhound.text import fold, truncate

MAX_BULLETS_PER_ROLE = 5
_STOP = set(
    "a an and the of to for in on with at by from as is are be or your you our we will this that it "
    "role team work working experience ability skills strong including across using use help".split()
)


@dataclass
class TailoredEntry:
    heading: str  # "Growth Strategist"
    org: str  # company / project name
    dates: str
    location: str
    url: str
    bullets: list[str]


@dataclass
class Tailored:
    summary: str
    experience: list[TailoredEntry]
    projects: list[TailoredEntry]
    skills: list[str]
    warnings: list[str] = field(default_factory=list)
    used_llm: bool = False
    # what the AI changed, for the before/after view: {"where", "before", "after", "kept"}
    changes: list[dict[str, str]] = field(default_factory=list)


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9+#.]{1,}", fold(text)) if w not in _STOP}


def rank_bullets(profile: Profile, job: dict[str, Any]) -> dict[str, float]:
    """Relevance to the job description, plus a real bonus for quantified results
    (recruiters skim for numbers). Title words count, but less than the JD body."""
    desc = _words(job.get("description") or "")
    title = _words(job.get("title") or "")
    scores = {}
    for bid, text, _ in profile.bullets():
        w = _words(text)
        metrics = len(re.findall(r"\d[\d,.]*\s*[%+kKmM]?", text))
        scores[bid] = len(w & desc) + 0.5 * len(w & title - desc) + min(3.0, 1.5 * metrics)
    return scores


def _dates(start: str, end: str) -> str:
    if not start and not end:
        return ""
    return f"{start} - {end or 'Present'}".strip(" -")


def _assemble(profile: Profile, chosen: dict[str, str], order: list[str]) -> tuple[list, list]:
    pos = {bid: i for i, bid in enumerate(order)}
    exp_entries, prj_entries = [], []
    for i, e in enumerate(profile.experience):
        ids = [f"e{i}b{j}" for j in range(len(e.bullets))]
        picked = sorted([b for b in ids if b in chosen], key=lambda b: pos.get(b, 999))
        if not picked and ids:  # never drop a whole role: keep its first bullet
            picked = [ids[0]]
            chosen.setdefault(ids[0], e.bullets[0])
        exp_entries.append(
            TailoredEntry(
                e.title,
                e.company,
                _dates(e.start, e.end),
                e.location,
                e.url,
                [chosen[b] for b in picked[:MAX_BULLETS_PER_ROLE]],
            )
        )
    for i, p in enumerate(profile.projects):
        ids = [f"p{i}b{j}" for j in range(len(p.bullets))]
        picked = sorted([b for b in ids if b in chosen], key=lambda b: pos.get(b, 999))
        if picked:
            prj_entries.append(
                TailoredEntry(p.name, ", ".join(p.tech), "", "", p.url, [chosen[b] for b in picked[:3]])
            )
    return exp_entries, prj_entries


def _order_skills(profile: Profile, job: dict[str, Any], preferred: list[str] | None = None) -> list[str]:
    all_skills = profile.all_skills()
    lookup = {s.lower(): s for s in all_skills}
    jd_words = _words(f"{job.get('title', '')} {job.get('description', '')}")
    ordered: list[str] = []
    for s in preferred or []:
        real = lookup.get(str(s).lower())
        if real and real not in ordered:
            ordered.append(real)

    def relevance(skill: str) -> float:
        words = [w for w in _words(skill) if len(w) > 2] or list(_words(skill))
        return sum(w in jd_words for w in words) / len(words) if words else 0.0

    relevant = sorted(
        (s for s in all_skills if s not in ordered and relevance(s) >= 0.5), key=lambda s: -relevance(s)
    )
    ordered += relevant
    ordered += [s for s in all_skills if s not in ordered]
    return ordered


def tailor_basic(profile: Profile, job: dict[str, Any]) -> Tailored:
    """No-AI tailoring: reorder your real bullets by relevance. Zero hallucination risk."""
    ranks = rank_bullets(profile, job)
    all_b = {bid: text for bid, text, _ in profile.bullets()}
    order = sorted(all_b, key=lambda b: -ranks.get(b, 0))
    chosen = dict(all_b)
    exp, prj = _assemble(profile, chosen, order)
    return Tailored(profile.basics.summary, exp, prj, _order_skills(profile, job), [], False)


TAILOR_SYSTEM = """You tailor a resume to a job WITHOUT inventing anything.

Hard rules (breaking any of these gets the candidate rejected):
- Use ONLY facts from the candidate's bullets. Never add numbers, tools, employers, titles or achievements.
- You may reorder, select, and lightly rephrase bullets to mirror the job's language,
  but every number must stay exactly as written in the original bullet.
- Each rewritten bullet: one line, starts with a strong verb, max 28 words.
- Summary: 2 sentences max, built only from the candidate's facts. No buzzwords, no "passionate".
- Skills: choose only from the candidate's skill list, most relevant first.

Reply with ONLY JSON:
{"summary": "...",
 "bullets": {"<bullet_id>": "<rewritten text>", ...},   // only bullets worth including
 "order": ["<bullet_id>", ...],                         // most relevant first
 "skills": ["...", ...]}"""


def tailor(profile: Profile, job: dict[str, Any], llm: LLM | None) -> Tailored:
    base = tailor_basic(profile, job)
    if llm is None or not llm.enabled or not profile.bullets():
        return base

    bullets = profile.bullets()
    listing = "\n".join(f"[{bid}] ({where}) {text}" for bid, text, where in bullets)
    user = (
        f"JOB\n{job_brief(job, 5000)}\n\nCANDIDATE SUMMARY\n{profile.basics.summary or '(none)'}"
        f"\n\nCANDIDATE BULLETS\n{listing}\n\nCANDIDATE SKILLS\n{', '.join(profile.all_skills())}"
    )
    try:
        data = llm.complete_json(TAILOR_SYSTEM, user, max_tokens=1800)
    except (LLMError, ValueError) as e:
        base.warnings.append(f"AI tailoring failed, used your original bullets instead ({e})")
        return base

    corpus = profile.corpus()
    source = {bid: text for bid, text, _ in bullets}
    where = {bid: w for bid, _, w in bullets}
    warnings: list[str] = []
    changes: list[dict[str, str]] = []
    chosen: dict[str, str] = {}
    raw_bullets = data.get("bullets") if isinstance(data.get("bullets"), dict) else {}
    for bid, text in raw_bullets.items():
        if bid not in source or not isinstance(text, str) or not text.strip():
            continue
        text = text.strip().lstrip("-• ").strip()
        problems = guard.check(text, source[bid], corpus)
        if problems:
            warnings.append(f"Kept your original wording for one bullet ({problems[0]})")
            chosen[bid] = source[bid]
            changes.append({"where": where[bid], "before": source[bid], "after": text, "kept": problems[0]})
        else:
            chosen[bid] = truncate(text, 260)
            if chosen[bid] != source[bid]:
                changes.append({"where": where[bid], "before": source[bid], "after": chosen[bid], "kept": ""})
    if not chosen:
        base.warnings.append("AI returned no usable bullets, used your original bullets instead")
        return base

    order = [b for b in data.get("order") or [] if b in chosen] + [b for b in chosen]
    exp, prj = _assemble(profile, chosen, list(dict.fromkeys(order)))

    summary = str(data.get("summary") or "").strip()
    if summary:
        problems = guard.check(summary, corpus, corpus)
        if problems:
            warnings.append(f"Used your own summary because the AI one failed the fact check ({problems[0]})")
            changes.insert(
                0,
                {"where": "summary", "before": profile.basics.summary, "after": summary, "kept": problems[0]},
            )
            summary = profile.basics.summary
        elif summary != profile.basics.summary:
            changes.insert(
                0, {"where": "summary", "before": profile.basics.summary, "after": summary, "kept": ""}
            )
    else:
        summary = profile.basics.summary

    preferred = [s for s in data.get("skills") or [] if isinstance(s, str)]
    dropped = [s for s in preferred if s.lower() not in {x.lower() for x in profile.all_skills()}]
    if dropped:
        warnings.append(f"Removed skills you don't list in your profile: {', '.join(dropped[:5])}")
    return Tailored(summary, exp, prj, _order_skills(profile, job, preferred), warnings, True, changes)


# --------------------------------------------------------------------------- #
# Cover letter
# --------------------------------------------------------------------------- #

COVER_SYSTEM = """Write a short, specific cover letter (120-180 words) for this candidate and job.
Sound like a real, confident student/early-career person: plain, direct, no clichés
("I am writing to express", "passionate", "esteemed", "fast-paced", "leverage").
Use ONLY the candidate's real facts. Never invent numbers, tools, or experiences.
Connect 2 of their concrete experiences to what the job actually needs.
End with one plain sentence, not a question. No placeholders like [Company].
Reply with only the letter text, starting with "Hi," or "Hello,"."""


def cover_letter(profile: Profile, job: dict[str, Any], llm: LLM) -> tuple[str, list[str]]:
    from offerhound.scoring import profile_brief

    text = llm.complete(
        COVER_SYSTEM, f"CANDIDATE\n{profile_brief(profile)}\n\nJOB\n{job_brief(job, 4500)}", max_tokens=700
    ).strip()
    job_text = f"{job.get('company', '')} {job.get('title', '')} {job.get('description', '')}"
    problems = guard.check(text, profile.corpus(), profile.corpus(), extra_allowed=job_text)
    sign = profile.basics.full_name
    if sign and sign not in text[-80:]:
        text = f"{text.rstrip()}\n\n{sign}"
    return text, problems


# --------------------------------------------------------------------------- #
# Application questions
# --------------------------------------------------------------------------- #

ANSWER_SYSTEM = """You answer one job application question for a candidate, in their voice:
plain, specific, confident, 2-4 sentences (max 90 words) unless the question asks for less.
Use ONLY the candidate's real facts. Never invent numbers, tools or experiences.
If the question can't be answered from their facts, reply exactly: NEEDS_HUMAN"""


def draft_answers(
    questions: list[dict[str, Any]], profile: Profile, job: dict[str, Any], llm: LLM | None
) -> list[dict[str, Any]]:
    from offerhound.scoring import profile_brief

    out = []
    job_text = f"{job.get('company', '')} {job.get('title', '')} {job.get('description', '')}"
    for q in questions:
        label = q.get("label", "")
        item = {**q, "answer": "", "source": "", "warnings": []}
        if is_sensitive(label):
            item["source"] = "you (sensitive question, never auto-filled)"
        elif q.get("type") in ("input_file",):
            item["source"] = "resume/cover letter upload"
        else:
            hit = bank_answer(label, profile)
            if hit:
                item["answer"], item["source"] = hit
            elif llm is not None and llm.enabled and q.get("type") in ("textarea", "input_text", ""):
                try:
                    ans = llm.complete(
                        ANSWER_SYSTEM,
                        f"CANDIDATE\n{profile_brief(profile)}\n\nJOB\n"
                        f"{job_brief(job, 2500)}\n\nQUESTION\n{label}",
                        max_tokens=300,
                    ).strip()
                except LLMError as e:
                    ans = ""
                    item["warnings"].append(str(e))
                if ans and "NEEDS_HUMAN" not in ans:
                    item["answer"] = ans
                    item["source"] = "AI draft (review it)"
                    item["warnings"] += guard.check(ans, profile.corpus(), profile.corpus(), job_text)
        out.append(item)
    return out
