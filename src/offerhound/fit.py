"""Fit check: what a posting actually asks for, and whether your profile shows it.

The AI reads the posting and your profile and fills in a checklist. None of it is
taken on trust:

* every requirement has to match a line that's really in the posting, or it's dropped
* every "you have this" has to point at a line that's really in your profile, or the
  requirement goes back to "missing"
* the verdict and the one-line summary are worked out here from the checked list,
  not written by the model

So each tick in the app sits next to your own words, and you can check it.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from offerhound import guard
from offerhound.config import Profile
from offerhound.llm import LLM
from offerhound.scoring import job_brief
from offerhound.text import fold, truncate

MAX_REQUIREMENTS = 10
MAX_LEAD = 3
STATUSES = ("met", "partial", "missing")

FIT_SYSTEM = """You compare one job posting with one candidate's profile.

1. List the posting's real requirements: skills, years or kind of experience, education,
   location, language or work-authorization rules. At most 10, most important first.
   Copy each one's wording from the posting. You may shorten it, but don't reword it.
   must = true only if the posting says it's required (required, must, minimum, you have...).
   Preferred, nice to have, bonus, plus = false.
2. For each requirement decide if the profile shows it: "met", "partial" or "missing".
   For met or partial, copy the exact words from the profile that prove it into "evidence".
   If you can't quote the profile, it is "missing". Never assume or stretch.
3. Pick up to 3 lines from the profile the candidate should lead with for this job,
   copied exactly.

Reply with ONLY a JSON object:
{"requirements": [{"text": "...", "must": true, "status": "met", "evidence": "..."}],
 "lead_with": ["...", "..."]}"""

_STOP = set(
    "a an and are as at be by for from has have in is it its of on or our the to we with you your "
    "will who this that their they them us able strong good great plus".split()
)
_SPLIT = re.compile(r"(?<=[.;!?])\s+|\n+|\s+[•·]\s+")


@dataclass
class Requirement:
    text: str
    must: bool
    status: str
    evidence: str = ""  # a real line from the profile, never the model's paraphrase


@dataclass
class Fit:
    verdict: str  # apply | stretch | skip
    summary: str
    requirements: list[Requirement] = field(default_factory=list)
    lead_with: list[str] = field(default_factory=list)
    dropped: int = 0  # requirements that weren't in the posting
    unproven: int = 0  # "you have this" claims we couldn't find in the profile
    profile_version: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9+#]+", " ", fold(text)).strip()


def _words(text: str) -> list[str]:
    return [
        w
        for w in _norm(text).split()
        if (len(w) > 2 or w in ("c", "r", "go", "ml", "ai", "ui", "ux")) and w not in _STOP
    ]


def lines_of(text: str) -> list[str]:
    return [ln.strip(" -*•\t") for ln in _SPLIT.split(text or "") if len(ln.strip()) > 2]


def find_line(quote: str, lines: list[str], need: float = 0.8) -> str:
    """The line that ``quote`` was taken from, or "" if it isn't really there.

    A line counts when it contains the quote outright, or when most of the quote's
    words show up in that same line (models trim and shorten when they copy)."""
    q = _norm(quote)
    if not q:
        return ""
    words = _words(quote)
    best, best_share = "", 0.0
    for line in lines:
        n = _norm(line)
        if q in n:
            return line
        if len(words) < 2:
            continue
        have = set(n.split())
        share = sum(w in have for w in words) / len(words)
        if share > best_share:
            best, best_share = line, share
    return best if best_share >= need else ""


def profile_lines(profile: Profile) -> list[str]:
    """Every fact in the profile as its own line, labelled so the model knows what it is."""
    b = profile.basics
    out = [f"Location: {b.location}"] if b.location and "TODO" not in b.location else []
    if b.headline:
        out.append(b.headline)
    if b.summary:
        out.append(b.summary)
    for e in profile.experience:
        out.append(f"{e.title} at {e.company} ({e.start} to {e.end or 'present'})")
        out += e.bullets
    for ed in profile.education:
        out.append(" ".join(x for x in (ed.degree, ed.school, ed.grade, ed.end) if x))
        out += ed.details
    for p in profile.projects:
        out.append(f"Project {p.name}" + (f" ({', '.join(p.tech)})" if p.tech else ""))
        out += p.bullets
    for group, items in profile.skills.items():
        if items:
            out.append(f"Skills ({group}): {', '.join(items)}")
    out += profile.certifications + profile.achievements
    auth = profile.answers.work_authorization
    if auth and "TODO" not in auth:
        out.append(f"Work authorization: {auth}")
    return [x for x in out if x and x.strip()]


def _evidence(claim: str, plines: list[str], corpus: str) -> str:
    """A real profile line backing ``claim``, or "" when there isn't one."""
    line = find_line(claim, plines)
    if not line:
        return ""
    # the guard catches numbers and names the claim adds on top of that line
    return line if not guard.check(claim, line, corpus) else ""


def verdict_for(reqs: list[Requirement]) -> tuple[str, str]:
    musts = [r for r in reqs if r.must] or reqs
    if not musts:
        return "stretch", "The posting doesn't spell out clear requirements, so read it yourself."
    met = sum(r.status == "met" for r in musts)
    partial = sum(r.status == "partial" for r in musts)
    missing = [r.text for r in musts if r.status == "missing"]
    label = "must-haves" if any(r.must for r in reqs) else "requirements"
    summary = f"You show {met} of {len(musts)} {label}"
    summary += f" ({partial} partly)." if partial else "."
    if missing:
        summary += " Missing: " + "; ".join(truncate(m, 60) for m in missing[:3]) + "."
    score = (met + 0.5 * partial) / len(musts)
    verdict = "apply" if score >= 0.8 else "stretch" if score >= 0.5 else "skip"
    return verdict, summary


def check(job: dict[str, Any], profile: Profile, llm: LLM) -> Fit:
    plines = profile_lines(profile)
    if not plines:
        raise ValueError("your profile is empty, so there's nothing to compare. Add your experience first.")
    posting = lines_of(job.get("description") or "")
    if not posting:
        raise ValueError("this job has no description to check against")
    user = "POSTING\n" + job_brief(job, 7000) + "\n\nPROFILE\n" + "\n".join(f"- {x}" for x in plines)
    data = llm.complete_json(FIT_SYSTEM, user, max_tokens=1800)

    corpus = profile.corpus() + "\n" + "\n".join(plines)
    reqs: list[Requirement] = []
    dropped = unproven = 0
    seen: set[str] = set()
    for raw in data.get("requirements") or []:
        if not isinstance(raw, dict) or len(reqs) >= MAX_REQUIREMENTS:
            continue
        text = str(raw.get("text") or "").strip()
        if not text or _norm(text) in seen:
            continue
        if not find_line(text, posting):
            dropped += 1  # not in the posting: the model made it up or misread
            continue
        seen.add(_norm(text))
        status = str(raw.get("status") or "missing").lower()
        status = status if status in STATUSES else "missing"
        evidence = ""
        if status != "missing":
            evidence = _evidence(str(raw.get("evidence") or ""), plines, corpus)
            if not evidence:
                unproven += 1
                status = "missing"
        reqs.append(Requirement(truncate(text, 200), bool(raw.get("must")), status, evidence))

    lead: list[str] = []
    for raw in data.get("lead_with") or []:
        line = _evidence(str(raw), plines, corpus) if isinstance(raw, str) else ""
        if line and line not in lead:
            lead.append(line)
        if len(lead) >= MAX_LEAD:
            break

    if not reqs:
        raise ValueError(
            "the AI didn't return any requirements it could back up with the posting. Try again."
        )
    verdict, summary = verdict_for(reqs)
    return Fit(verdict, summary, reqs, lead, dropped, unproven)
