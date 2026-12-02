"""Mapping application-form questions to answers you've already written.

Rule #1: sensitive/demographic questions (gender, race, disability, veteran
status, ...) are NEVER auto-answered. You answer those yourself, or not at all.
"""

from __future__ import annotations

import re

from offerhound.config import Profile, real
from offerhound.text import fold

SENSITIVE_RE = re.compile(
    r"\b(gender|sex|pronoun|race|racial|ethnic|ethnicity|hispanic|latino|veteran|disabilit|"
    r"sexual orientation|lgbt|religio|caste|age\b|date of birth|birth ?date|marital|pregnan|"
    r"criminal|convict|arrest|national origin|citizenship status)",
    re.I,
)


def is_sensitive(label: str) -> bool:
    return bool(SENSITIVE_RE.search(label or ""))


# (pattern, profile attribute path) checked in order; first match wins.
_RULES: list[tuple[str, str]] = [
    (r"\b(first|given) ?name\b", "basics.first_name"),
    (r"\b(last|family|sur) ?name\b|\bsurname\b", "basics.last_name"),
    (r"^(full )?name\b|\bfull name\b|^your name\b|^legal name", "basics.full_name"),
    (r"\be-?mail\b", "basics.email"),
    (r"\b(phone|mobile|contact number|whatsapp)\b", "basics.phone"),
    (r"\blinked ?in\b", "basics.linkedin"),
    (r"\bgit ?hub\b", "basics.github"),
    (r"\b(twitter|x\.com|x profile)\b", "basics.twitter"),
    (r"\b(portfolio|personal (web)?site|website|blog|other (url|link|website))\b", "basics.portfolio"),
    (
        r"\b(current (location|city)|where are you (located|based)|^location$|^city$|city of residence)\b",
        "basics.location",
    ),
    (r"\b(current (company|employer)|^company$|^organization$|^org$)\b", "basics.current_company"),
    (r"\b(sponsor|sponsorship|visa)\b", "answers.sponsorship"),
    (
        r"\b(authori[sz]ed to work|work authori[sz]ation|right to work|eligible to work|legally)\b",
        "answers.work_authorization",
    ),
    (r"\b(notice period)\b", "answers.notice_period"),
    (
        r"\b(start date|earliest start|when can you start|availability|available to start|join(ing)? date)\b",
        "answers.start_date",
    ),
    (r"\b(salary|compensation|stipend|ctc|pay expectation|expected pay)\b", "answers.expected_compensation"),
    (r"\b(relocat)\w*", "answers.relocation"),
    (
        r"\b(how did you hear|where did you (hear|find)|referr?al source|source of application)\b",
        "answers.how_did_you_hear",
    ),
]


def _resolve(profile: Profile, path: str) -> str:
    obj: object = profile
    for part in path.split("."):
        obj = getattr(obj, part, "")
    return real(str(obj or ""))


def bank_answer(label: str, profile: Profile) -> tuple[str, str] | None:
    """Return (answer, source_field) for a question label, or None."""
    if is_sensitive(label):
        return None
    lab = fold(label)
    for q, ans in profile.answers.custom.items():
        if fold(q) == lab and real(ans):
            return real(ans), f"answers.custom['{q}']"
    for pattern, path in _RULES:
        if re.search(pattern, lab):
            value = _resolve(profile, path)
            return (value, path) if value else None
    for q, ans in profile.answers.custom.items():
        fq = fold(q)
        if len(fq) > 8 and (fq in lab or lab in fq) and real(ans):
            return real(ans), f"answers.custom['{q}']"
    return None


def best_option(options: list[str], desired: str) -> str | None:
    """Choose the select/radio option that best matches a desired answer."""
    if not options or not desired:
        return None
    d = fold(desired)
    opts = [
        (o, fold(o)) for o in options if o and fold(o) not in ("select...", "select", "--", "please select")
    ]
    for o, fo in opts:
        if fo == d:
            return o
    yes = re.match(r"^(yes|y|true|i am|i do|i will)\b", d)
    no = re.match(r"^(no|n|false|i am not|i do not|i don't|i won't|not)\b", d)
    for o, fo in opts:
        if yes and re.match(r"^yes\b", fo):
            return o
        if no and re.match(r"^no\b", fo):
            return o
    for o, fo in opts:
        if len(fo) > 2 and (fo in d or d in fo):
            return o
    return None
