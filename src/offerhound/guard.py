"""The anti-hallucination guard.

LLMs love to "improve" resumes by inventing numbers, tools and employers.
That's how candidates get caught in interviews. This guard checks every
AI-written line against what you actually put in your profile:

* any number that isn't in the source fact is a violation
* any proper noun / tool / acronym that isn't anywhere in your profile is a violation

Violating resume bullets are reverted to your original wording. Violations
in cover letters/answers are shown to you as warnings before anything is sent.
"""

from __future__ import annotations

import re

from offerhound.text import fold

_NUM_RE = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s*(%|k|m|x|lakh|lakhs|crore|cr)?(?![a-z])", re.I)
_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#]*(?:[.\-/][A-Za-z0-9+#]+)*")

# Capitalized words that are fine anywhere (months, days, pronoun, generic titles).
_ALWAYS_OK = {
    "i",
    "i'm",
    "i've",
    "i'd",
    "jan",
    "feb",
    "mar",
    "apr",
    "may",
    "jun",
    "jul",
    "aug",
    "sep",
    "sept",
    "oct",
    "nov",
    "dec",
    "january",
    "february",
    "march",
    "april",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    "dear",
    "hiring",
    "manager",
    "team",
    "regards",
    "sincerely",
    "thanks",
    "thank",
    "best",
    "hi",
    "hello",
    "present",
    "ok",
}


def numbers(text: str) -> set[str]:
    out = set()
    for m in _NUM_RE.finditer(text or ""):
        digits = m.group(1).replace(",", "")
        if digits.endswith(".0"):
            digits = digits[:-2]
        suffix = (m.group(2) or "").lower()
        suffix = {"lakhs": "lakh", "cr": "crore"}.get(suffix, suffix)
        out.add(digits + suffix)
    return out


def _sentence_start(text: str, idx: int) -> bool:
    j = idx - 1
    while j >= 0 and text[j] in " \t\"'([*-•":
        j -= 1
    return j < 0 or text[j] in ".!?:\n;"


def proper_terms(text: str) -> set[str]:
    """Tokens that look like names, tools, companies or acronyms."""
    terms = set()
    for m in _TOKEN_RE.finditer(text or ""):
        tok = m.group(0)
        clean = tok.strip(".-/")
        if len(clean) < 2:
            continue
        has_special = bool(re.search(r"[+#]|\.[a-z]{2,3}$", clean))
        camel = bool(re.search(r"[a-z][A-Z]", clean))
        allcaps = clean.isupper() and len(clean) >= 2 and clean.isalpha()
        capital = clean[0].isupper() and not _sentence_start(text, m.start())
        if has_special or camel or allcaps or capital:
            if fold(clean) not in _ALWAYS_OK:
                terms.add(clean)
    return terms


def check(new_text: str, source_text: str, corpus: str, extra_allowed: str = "") -> list[str]:
    """Return human-readable problems with ``new_text``. Empty list = clean.

    * numbers must appear in ``source_text`` (the specific fact being rewritten)
    * proper terms must appear somewhere in ``corpus`` or ``extra_allowed``
    """
    problems: list[str] = []
    allowed_nums = numbers(source_text) | numbers(extra_allowed)
    for n in sorted(numbers(new_text) - allowed_nums):
        problems.append(f"number '{n}' isn't in your profile")
    haystack = fold(f"{corpus}\n{extra_allowed}")
    for term in sorted(proper_terms(new_text)):
        if fold(term) not in haystack:
            problems.append(f"'{term}' isn't mentioned anywhere in your profile")
    return problems
