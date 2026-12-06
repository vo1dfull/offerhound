"""Turn the resume you already have into profile.toml.

Supported inputs:
  .pdf            needs `pypdf` (pip install "offerhound[import]") or poppler's `pdftotext`
  .docx           read directly, no dependencies
  .txt / .md      read directly
  .json           JSON Resume format (https://jsonresume.org), mapped field by field

With an AI provider configured, the model structures the text, and every line
it returns is checked against the original resume with the same fact-check used
for tailoring: numbers and names that aren't in your resume are dropped. Without
AI a rule-based parser fills in what it can confidently find. Anything uncertain
is marked TODO so `offerhound doctor` points you at it.
"""

from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from offerhound import guard
from offerhound.text import clean_whitespace, fold, plain_chars, toml_str

MAX_INPUT_BYTES = 15 * 1024 * 1024
MAX_TEXT_CHARS = 18_000


class ImportFailed(Exception):
    pass


# --------------------------------------------------------------------------- #
# Text extraction
# --------------------------------------------------------------------------- #

_W_P_END = re.compile(r"</w:p>")
_W_TEXT = re.compile(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>|<w:tab\s*/>|<w:br\s*/>", re.S)


def _docx_text(path: Path) -> str:
    """Paragraph text from a .docx without an XML parser (no entity expansion risks)."""
    try:
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > 40 * 1024 * 1024:
                raise ImportFailed("that .docx is unusually large; export it as PDF or text instead")
            xml = z.read(info).decode("utf-8", "replace")
    except (zipfile.BadZipFile, KeyError):
        raise ImportFailed(f"{path.name} isn't a valid .docx file") from None
    lines = []
    for chunk in _W_P_END.split(xml):
        parts = []
        for m in _W_TEXT.finditer(chunk):
            if m.group(1) is not None:
                parts.append(html.unescape(m.group(1)))
            else:
                parts.append(" " if "tab" in m.group(0) else "\n")
        line = "".join(parts).strip()
        if line:
            bullet = "<w:numPr" in chunk
            lines.append(("• " if bullet else "") + line)
    return "\n".join(lines)


def _split_name(text: str, runs: list[tuple[float, str]]) -> str:
    """pypdf can glue the name to the line under it ("Sam RiveraData analyst") when the
    two sit close together. The name is the biggest text on the page, so cut after that."""
    if not runs:
        return text
    biggest = max(size for size, _ in runs)
    name = " ".join(t for size, t in runs if size > biggest * 0.98)
    end = text.find(name) + len(name)
    if 3 <= len(name) <= 60 and name in text and not text[end : end + 1].isspace():
        text = f"{text[:end]}\n{text[end:]}".rstrip("\n")
    return text


def _pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]
    except ImportError:
        PdfReader = None  # noqa: N806
    if PdfReader is not None:
        try:
            reader = PdfReader(str(path))
            runs: list[tuple[float, str]] = []  # (size on the page, text) for page one

            def note(text: str, cm: Any, tm: Any, font: Any, size: float) -> None:
                if text.strip():
                    runs.append((abs(size * tm[3] * cm[3]), text.strip()))

            pages = [
                page.extract_text(visitor_text=None if i else note) or ""
                for i, page in enumerate(reader.pages[:12])
            ]
            return _split_name("\n".join(pages), runs)
        except Exception as e:  # pypdf raises many error types on odd files
            raise ImportFailed(f"couldn't read {path.name}: {e}") from None
    exe = shutil.which("pdftotext")
    if exe:
        try:
            out = subprocess.run(
                [exe, "-layout", "-enc", "UTF-8", str(path), "-"],
                capture_output=True,
                timeout=60,
                check=True,
            )
            return out.stdout.decode("utf-8", "replace")
        except (subprocess.SubprocessError, OSError) as e:
            raise ImportFailed(f"pdftotext failed on {path.name}: {e}") from None
    raise ImportFailed(
        'Reading PDFs needs one small extra: pip install "offerhound[import]"  '
        "(or save your resume as .docx or .txt and import that)."
    )


def extract_text(path: Path) -> str:
    path = Path(path)
    if not path.is_file():
        raise ImportFailed(f"{path} not found")
    if path.stat().st_size > MAX_INPUT_BYTES:
        raise ImportFailed(f"{path.name} is larger than 15 MB; that's not a resume")
    ext = path.suffix.lower()
    if ext == ".pdf":
        text = _pdf_text(path)
    elif ext == ".docx":
        text = _docx_text(path)
    elif ext in (".txt", ".md", ".markdown", ".text", ".rst"):
        text = path.read_text(encoding="utf-8", errors="replace")
    elif ext in (".doc", ".pages", ".rtf", ".odt"):
        raise ImportFailed(f"{ext} files aren't supported. Save it as PDF, DOCX or TXT and try again.")
    else:
        raise ImportFailed(f"don't know how to read {ext or 'that'} files (use PDF, DOCX, TXT, MD or JSON)")
    text = plain_chars(text.replace("\r", "").replace("­", ""))
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # re-join hyphenated line breaks
    text = clean_whitespace(text)
    if len(re.sub(r"\s", "", text)) < 80:
        raise ImportFailed(
            f"found almost no text in {path.name}. If it's a scanned image, export a text-based PDF "
            "or paste it into a .txt file."
        )
    return text


# --------------------------------------------------------------------------- #
# Result
# --------------------------------------------------------------------------- #


@dataclass
class Imported:
    data: dict[str, Any]
    notes: list[str] = field(default_factory=list)
    used_llm: bool = False
    source_text: str = ""


def _blank() -> dict[str, Any]:
    return {
        "basics": {
            "first_name": "",
            "last_name": "",
            "email": "",
            "phone": "",
            "location": "",
            "headline": "",
            "summary": "",
            "linkedin": "",
            "github": "",
            "portfolio": "",
        },
        "experience": [],
        "education": [],
        "projects": [],
        "skills": {},
        "certifications": [],
        "achievements": [],
    }


# --------------------------------------------------------------------------- #
# Shared extractors
# --------------------------------------------------------------------------- #

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<![\w/])\+?\d[\d ()\-.]{7,}\d(?![\w/])")
_URL = re.compile(r"(?:https?://)?(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?:/[^\s,;|)]*)?", re.I)
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_DATE = rf"(?:{_MONTH}\s*'?\d{{2,4}}|\d{{1,2}}/\d{{2,4}}|\d{{4}})"
_RANGE = re.compile(
    rf"(?P<start>{_DATE})\s*(?:-|–|—|to|until)\s*(?P<end>{_DATE}|present|current|now|ongoing|today)",
    re.I,
)
_BULLET = re.compile(r"^\s*(?:[•\-*▪◦●‣–—►■□➢✓]|\d{1,2}[.)])\s+")
_ROLE_WORDS = (
    "engineer",
    "intern",
    "developer",
    "manager",
    "analyst",
    "designer",
    "lead",
    "associate",
    "specialist",
    "consultant",
    "strategist",
    "writer",
    "scientist",
    "researcher",
    "assistant",
    "coordinator",
    "officer",
    "executive",
    "head",
    "founder",
    "co-founder",
    "member",
    "volunteer",
    "director",
    "architect",
    "administrator",
    "representative",
    "editor",
    "marketer",
    "trainee",
    "apprentice",
    "fellow",
    "tutor",
    "teaching",
    "president",
    "contributor",
    "freelance",
    "freelancer",
    "creator",
    "programmer",
)


_TLDS = {
    "com",
    "dev",
    "io",
    "me",
    "xyz",
    "app",
    "co",
    "in",
    "org",
    "net",
    "ai",
    "page",
    "site",
    "tech",
    "design",
    "so",
    "sh",
    "gg",
    "info",
    "us",
    "uk",
    "ca",
    "de",
    "eu",
    "work",
    "studio",
    "art",
    "blog",
    "online",
    "codes",
}
_URL_ONLY = re.compile(r"https?://|www\.|\.(?:com|dev|io|me)\b", re.I)


def _site_like(low: str) -> bool:
    """A personal site, not "B.Tech", "e.g." or "node.js"."""
    host = re.sub(r"^https?://(www\.)?", "", low).split("/")[0]
    return host.rsplit(".", 1)[-1] in _TLDS and len(host.split(".")[0]) >= 2


def contacts(text: str) -> dict[str, str]:
    out = {"email": "", "phone": "", "linkedin": "", "github": "", "portfolio": ""}
    head = text[:3000]
    if m := _EMAIL.search(head):
        out["email"] = m.group(0)
    for m in _PHONE.finditer(head):
        digits = re.sub(r"\D", "", m.group(0))
        if 9 <= len(digits) <= 15 and not re.fullmatch(r"(19|20)\d{2}(19|20)\d{2}", digits):
            out["phone"] = m.group(0).strip()
            break
    for m in _URL.finditer(head):
        url = m.group(0).rstrip(".")
        low = url.lower()
        if "@" in head[max(0, m.start() - 1) : m.start()] or low.endswith((".pdf", ".doc", ".docx")):
            continue
        full = url if low.startswith("http") else f"https://{url}"
        if "linkedin.com/" in low and not out["linkedin"]:
            out["linkedin"] = full
        elif "github.com/" in low and not out["github"]:
            out["github"] = full
        elif (
            not out["portfolio"]
            and not any(s in low for s in ("linkedin.", "github.", "gmail.", "outlook.", "yahoo."))
            and _site_like(low)
            and not _EMAIL.search(url)
        ):
            out["portfolio"] = full
    return out


def _split_range(line: str) -> tuple[str, str, str]:
    """(line without dates, start, end)."""
    m = _RANGE.search(line)
    if not m:
        return line, "", ""
    end = m.group("end")
    end = "" if fold(end) in ("present", "current", "now", "ongoing", "today") else end
    rest = (line[: m.start()] + line[m.end() :]).strip(" |,-–—()")
    return rest, m.group("start").strip(), end.strip()


# --------------------------------------------------------------------------- #
# Rule-based parser
# --------------------------------------------------------------------------- #

_SECTIONS = {
    "summary": (
        "summary",
        "profile",
        "about",
        "about me",
        "objective",
        "career objective",
        "professional summary",
        "personal statement",
    ),
    "experience": (
        "experience",
        "work experience",
        "professional experience",
        "employment",
        "employment history",
        "work history",
        "internships",
        "internship",
        "internship experience",
        "relevant experience",
        "experience & internships",
    ),
    "education": (
        "education",
        "academic background",
        "academics",
        "academic qualifications",
        "qualifications",
        "education & training",
    ),
    "projects": (
        "projects",
        "personal projects",
        "academic projects",
        "key projects",
        "selected projects",
        "side projects",
        "open source",
    ),
    "skills": (
        "skills",
        "technical skills",
        "core skills",
        "key skills",
        "skills & tools",
        "tools",
        "technologies",
        "tech stack",
        "competencies",
        "core competencies",
        "skills & interests",
        "skills and tools",
    ),
    "certifications": (
        "certifications",
        "certificates",
        "licenses & certifications",
        "courses",
        "certifications & courses",
        "training",
    ),
    "achievements": (
        "achievements",
        "awards",
        "honors",
        "honours",
        "awards & achievements",
        "accomplishments",
        "key achievements",
        "selected achievements",
        "impact",
        "key impact",
        "selected impact",
        "results",
        "key results",
        "selected results",
        "highlights",
        "extracurricular",
        "extracurriculars",
        "leadership",
        "positions of responsibility",
        "activities",
        "volunteering",
    ),
}
_HEADER_LOOKUP = {h: key for key, heads in _SECTIONS.items() for h in heads}


def _section_of(line: str) -> str | None:
    t = fold(line).strip(" :-–—_|#*")
    t = re.sub(r"\s+", " ", t)
    if len(t) > 40:
        return None
    return _HEADER_LOOKUP.get(t)


def _strip_bullet(line: str) -> str:
    return _BULLET.sub("", line).strip()


def _looks_like_title(part: str) -> bool:
    return any(re.search(rf"\b{re.escape(w)}\b", fold(part)) for w in _ROLE_WORDS)


_LABEL = re.compile(r"[A-Za-z][\w &/+-]{1,38}:\s")
_FIGURE = re.compile(r"[~+$₹€£]?\d[\d,.]*[+%kKmM]?(?:\s|$)")
_NAMED = re.compile(r"(?P<name>[^–—:|]{2,70}?)(?:\s+[–—-]|:)\s+(?P<about>.+)")
_COMPANY_DOT = re.compile(r"\b(?:inc|ltd|llc|corp|co|pvt|bros)\.$", re.I)


def _headerish(line: str, after: list[str]) -> bool:
    """Could this line open a new job? It, or the line or two under it, has dates or a job title."""
    if _FIGURE.match(line) or (line.endswith(".") and not _COMPANY_DOT.search(line)):
        return False
    for ln in [line, *after[:2]]:
        if _BULLET.match(ln):
            break
        if _RANGE.search(ln) or (len(ln.split()) <= 10 and ("|" in ln or _looks_like_title(ln))):
            return True
    return False


def _continues(prev: str, line: str, after: list[str], width: int) -> bool:
    """Is `line` the rest of `prev`, cut off at the edge of the page?"""
    if _BULLET.match(line) or _LABEL.match(line):
        return False
    first = line.split()[0]
    reach = len(prev) + 1 + len(first)  # a line breaks where the next word didn't fit
    if first[0].islower() and first == first.lower():
        return reach >= width * 0.75 and not ("|" in line and len(line.split()) <= 10)
    if prev.endswith(".") and (m := _NAMED.fullmatch(line)) and len(m["name"].split()) <= 5:
        return False  # the next "Name - what it is" in a list
    return reach >= width * 0.9 and not _headerish(line, after)


def _unwrap(lines: list[str], width: int) -> list[str]:
    """PDFs give one line of text per printed line. Put the wrapped ones back together."""
    out: list[str] = []
    for i, line in enumerate(lines):
        if out and _continues(lines[i - 1], line, lines[i + 1 :], width):
            out[-1] += f" {line}"
        else:
            out.append(line)
    return out


def _listed_projects(lines: list[str]) -> list[dict[str, Any]]:
    """One project per line, "Name - what it is". Empty if the section isn't written that way."""
    out = []
    for line in lines:
        m = _NAMED.fullmatch(_strip_bullet(line))
        if not m or len(m["name"].split()) > 7 or len(m["about"].split()) < 4:
            return []
        urls = [u.rstrip(".") for u in _URL.findall(line) if _site_like(u.lower().rstrip("."))]
        url = urls[0] if urls else ""
        out.append(
            {
                "name": re.sub(r"\s*\([^)]*\.[^)]*\)", "", m["name"]).strip(),
                "url": url if not url or url.startswith("http") else f"https://{url}",
                "tech": [],
                "bullets": [m["about"]],
            }
        )
    return out


def _entry_from_header(header_lines: list[str]) -> dict[str, str]:
    text = " | ".join(header_lines)
    rest, start, end = _split_range(text)
    parts = [p.strip() for p in re.split(r"\s*(?:\||–|—|·|•|,|\bat\b|@| - )\s*", rest) if p.strip()]
    title = company = location = ""
    for p in parts:
        if not title and _looks_like_title(p):
            title = p
        elif not company:
            company = p
        elif not location and len(p.split()) <= 4:
            location = p
    if not title and len(parts) >= 2:
        title = parts[1] if parts[0] == company else parts[0]
    return {"title": title, "company": company, "start": start, "end": end, "location": location}


def _parse_entries(lines: list[str]) -> list[tuple[list[str], list[str]]]:
    """Group lines into (header_lines, bullets)."""
    entries: list[tuple[list[str], list[str]]] = []
    header: list[str] = []
    bullets: list[str] = []
    dated = any(_RANGE.search(ln) for ln in lines)
    for i, line in enumerate(lines):
        is_bullet = bool(_BULLET.match(line)) or len(line.split()) > 14
        if bullets and dated and not is_bullet:
            # where jobs have dates, a loose line without any belongs to the job above it
            is_bullet = not _headerish(line, lines[i + 1 :])
        if is_bullet:
            if not header and not entries:
                header = ["TODO"]
            bullets.append(_strip_bullet(line))
        else:
            if bullets:
                entries.append((header, bullets))
                header, bullets = [], []
            if len(header) < 3:
                header.append(line)
    if header or bullets:
        entries.append((header, bullets))
    return entries


_DEGREE = re.compile(
    r"\b(b\.?\s?tech|b\.?e\.?|bachelor|master|m\.?\s?tech|mba|b\.?sc|m\.?sc|ph\.?d|diploma|degree|b\.?com|"
    r"bca|mca|b\.?a\.?|m\.?a\.?|b\.?s\.?c?\.?|m\.?s\.?c?\.?|class (?:x|xii|12|10)|high school|secondary|"
    r"associate)(?![a-z])",
    re.I,
)
_SCHOOL = re.compile(r"\b(university|college|institute|school|academy|iit|nit|iiit|bits|polytechnic)\b", re.I)
_GRADE = re.compile(
    r"\b(?:c?gpa|percentage|grade)\b[^,|]*|\b\d{1,2}(?:\.\d+)?\s*%|\b\d\.\d{1,2}\s*/\s*10\b", re.I
)


def _parse_education(lines: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for raw in lines:
        line = _strip_bullet(raw)
        rest, start, end = _split_range(line)
        if not start and (m := re.search(r"\b(19|20)\d{2}\b", line)):
            # single year like "2025" or "Expected 2028"
            end = m.group(0) if not start else end
        grade = _GRADE.search(rest)
        if _SCHOOL.search(rest) and (cur is None or cur.get("school")):
            cur = {
                "school": "",
                "degree": "",
                "start": "",
                "end": "",
                "location": "",
                "grade": "",
                "details": [],
            }
            out.append(cur)
        if cur is None:
            cur = {
                "school": "",
                "degree": "",
                "start": "",
                "end": "",
                "location": "",
                "grade": "",
                "details": [],
            }
            out.append(cur)
        if _SCHOOL.search(rest) and _DEGREE.search(rest):
            # "BSc Statistics, University of Toronto" or the other way round
            parts = [x.strip() for x in re.split(r"\s*[|,–—]\s*(?=\D)", rest) if x.strip()]
            schools = [x for x in parts if _SCHOOL.search(x) and not _DEGREE.search(x)]
            degrees = [x for x in parts if _DEGREE.search(x) and not _SCHOOL.search(x)]
            if not cur["school"]:
                cur["school"] = schools[0] if schools else parts[0]
            if not cur["degree"]:
                cur["degree"] = degrees[0] if degrees else rest.replace(cur["school"], "").strip(" ,|–—")
                # "B.Tech, Computer Science": the subject is part of the degree
                nxt = parts[parts.index(degrees[0]) + 1 :][:1] if degrees else []
                if nxt and len(cur["degree"].split()) <= 2 and len(nxt[0].split()) <= 9:
                    if not _SCHOOL.search(nxt[0]) and not re.search(r"\d", nxt[0]):
                        cur["degree"] += f", {nxt[0]}"
        elif _SCHOOL.search(rest) and not cur["school"]:
            cur["school"] = rest
        elif _DEGREE.search(rest) and not cur["degree"]:
            cur["degree"] = rest
        if grade and not cur["grade"]:
            cur["grade"] = grade.group(0).strip()
        if start and not cur["start"]:
            cur["start"], cur["end"] = start, end
        elif end and not cur["end"]:
            cur["end"] = end
        if (
            not _SCHOOL.search(rest)
            and not _DEGREE.search(rest)
            and not grade
            and rest
            and len(rest.split()) > 3
        ):
            cur["details"].append(rest)
    return [e for e in out if e["school"] or e["degree"]]


def _parse_skills(lines: list[str]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    # "Languages: Python, SQL. Tools: Git" on one line is two groups
    split = [x for raw in lines for x in re.split(r"(?<=[.;])\s+(?=[A-Z][\w &/+-]{1,38}:\s)", raw)]
    for raw in split:
        line = _strip_bullet(raw)
        key = "core"
        if ":" in line and len(line.split(":", 1)[0].split()) <= 4:
            label, line = line.split(":", 1)
            key = re.sub(r"[^a-z0-9]+", "_", fold(label)).strip("_") or "core"
        items = [s.strip(" .") for s in re.split(r"[,;|•·]| {2,}", line) if s.strip(" .")]
        items = [s for s in items if 1 <= len(s) <= 40]
        if items:
            groups.setdefault(key, [])
            groups[key] += [s for s in items if s not in groups[key]]
    return groups


_MD_HEADING = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+", re.M)
_MD_STRONG = re.compile(r"(\*\*|__)(.+?)\1")
_MD_LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\s]+)\)")
_PLACE = re.compile(r"[A-Za-zÀ-ÿ .'-]+,\s*[A-Za-zÀ-ÿ .'-]+")


def _plain(text: str) -> str:
    """Markdown resumes: drop heading marks and bold, keep link targets for contacts()."""
    text = _MD_HEADING.sub("", text)
    text = _MD_STRONG.sub(r"\2", text)
    return _MD_LINK.sub(
        lambda m: m.group(1) if m.group(1) == m.group(2) else f"{m.group(1)} {m.group(2)}", text
    )


def heuristic(text: str) -> Imported:
    data = _blank()
    notes: list[str] = []
    text = _plain(text)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    data["basics"].update(contacts(text))
    # "you@x.com | +1 555 0100 | Toronto, Canada": the place is the part that reads like one
    for ln in lines[:6]:
        parts = [x.strip() for x in re.split(r"[|•·]", ln)]
        if len(parts) < 2:
            continue
        place = next((x for x in parts if _PLACE.fullmatch(x) and len(x.split()) <= 5), "")
        if place:
            data["basics"]["location"] = place
            break

    # Name: first short, letters-only line near the top.
    for ln in lines[:6]:
        words = ln.replace(",", " ").split()
        if (
            2 <= len(words) <= 4
            and not _section_of(ln)
            and not any(ch.isdigit() for ch in ln)
            and "@" not in ln
            and all(re.fullmatch(r"[A-Za-zÀ-ÿ.'-]+", w) for w in words)
        ):
            data["basics"]["first_name"] = words[0].title() if words[0].isupper() else words[0]
            last = " ".join(words[1:])
            data["basics"]["last_name"] = last.title() if last.isupper() else last
            break

    sections: dict[str, list[str]] = {}
    current = "top"
    for n, ln in enumerate(lines):
        sec = _section_of(ln)
        if sec:
            current = sec
            continue
        if n and ln == lines[0]:
            continue  # your name again, at the top or bottom of page two
        sections.setdefault(current, []).append(ln)
    width = sorted(len(ln) for ln in lines)[int(len(lines) * 0.9)] if lines else 0
    for key in ("experience", "projects", "education", "skills", "certifications", "achievements"):
        if key in sections:
            sections[key] = _unwrap(sections[key], width)

    top = sections.get("top", [])
    for ln in top[1:4]:
        if (
            not _EMAIL.search(ln)
            and not _PHONE.search(ln)
            and 2 <= len(ln.split()) <= 14
            and not _URL_ONLY.search(ln)
        ):
            data["basics"]["headline"] = ln
            break
    if sections.get("summary"):
        data["basics"]["summary"] = " ".join(_strip_bullet(x) for x in sections["summary"])[:900]

    for header, bullets in _parse_entries(sections.get("experience", [])):
        e = _entry_from_header(header)
        if not e["company"]:
            e["company"] = "TODO company"
        if not e["title"]:
            e["title"] = "TODO title"
        data["experience"].append({**e, "bullets": bullets})
    data["projects"] = _listed_projects(sections.get("projects", []))
    for header, bullets in [] if data["projects"] else _parse_entries(sections.get("projects", [])):
        name_line, _, _ = _split_range(header[0] if header else "TODO project")
        name, _, tech = name_line.partition("|")
        if not tech.strip():
            # a line of its own under the name: "Python, scikit-learn" or "Tech: React, Node"
            for extra in header[1:3]:
                extra = re.sub(r"^(tech(nologies)?|stack|built with|tools)\s*:\s*", "", extra, flags=re.I)
                parts = [t.strip() for t in re.split(r"[,/]", extra) if t.strip()]
                if len(parts) >= 2 and all(len(t.split()) <= 3 for t in parts):
                    tech = extra
                    break
        data["projects"].append(
            {
                "name": name.strip(" -–—") or "TODO project",
                "url": "",
                "tech": [t.strip() for t in re.split(r"[,/]", tech) if t.strip()][:10],
                "bullets": bullets,
            }
        )
    data["education"] = _parse_education(sections.get("education", []))
    data["skills"] = _parse_skills(sections.get("skills", []))
    # one per line, or all in a row with semicolons (not the ones inside brackets)
    certs = [c for x in sections.get("certifications", []) for c in re.split(r";\s+(?![^()]*\))", x)]
    data["certifications"] = [_strip_bullet(x) for x in certs if x.strip()][:20]
    data["achievements"] = [_strip_bullet(x) for x in sections.get("achievements", [])][:20]

    if not data["experience"] and not data["projects"]:
        notes.append("Couldn't find an Experience or Projects section; add your roles by hand.")
    unsure = sum(1 for e in data["experience"] if "TODO" in e["company"] + e["title"])
    if unsure:
        notes.append(f"{unsure} role(s) need their company or title checked (marked TODO).")
    notes.append("Parsed without AI: check job titles vs company names, they're easy to mix up.")
    return Imported(data, notes, False, text)


# --------------------------------------------------------------------------- #
# AI parser (fact-checked)
# --------------------------------------------------------------------------- #

IMPORT_SYSTEM = """You convert a resume into structured JSON. Copy facts EXACTLY as written.
Never invent, embellish, summarize, translate or add anything. If something isn't in the resume, use "".

Return ONLY this JSON object:
{"basics": {"first_name": "", "last_name": "", "email": "", "phone": "", "location": "", "headline": "",
            "summary": "", "linkedin": "", "github": "", "portfolio": ""},
 "experience": [{"company": "", "title": "", "start": "", "end": "", "location": "", "bullets": [""]}],
 "education": [{"school": "", "degree": "", "start": "", "end": "", "location": "", "grade": "", "details": [""]}],
 "projects": [{"name": "", "url": "", "tech": [""], "bullets": [""]}],
 "skills": {"<group name from the resume, or core>": [""]},
 "certifications": [""],
 "achievements": [""]}

Rules:
- Bullets: copied word for word. Only repair broken line wraps or hyphenation from PDF extraction.
- Dates exactly as written ("Jan 2024", "2023"). A current role has end = "".
- Most recent experience first. Internships and freelance work count as experience.
- headline: the resume's own tagline under the name, if there is one. summary: its summary/objective text.
- URLs: full URLs as written."""


def _words_present(value: str, haystack_words: set[str]) -> bool:
    words = [w for w in re.findall(r"[a-z0-9+#]+", fold(value)) if len(w) > 1]
    if not words:
        return True
    hits = sum(w in haystack_words for w in words)
    return hits / len(words) >= 0.8


def _str(v: Any, limit: int = 400) -> str:
    return str(v).strip()[:limit] if isinstance(v, str | int | float) else ""


def _strs(v: Any, limit: int = 30) -> list[str]:
    return [s for s in (_str(x) for x in (v or [])[:limit]) if s] if isinstance(v, list) else []


def verify(raw: dict[str, Any], text: str) -> tuple[dict[str, Any], list[str]]:
    """Keep only what the resume actually says."""
    data = _blank()
    notes: list[str] = []
    words = set(re.findall(r"[a-z0-9+#]+", fold(text)))
    folded = fold(text)
    dropped_bullets = 0

    def fact(value: str) -> str:
        """A name/title/etc.: keep if its words are in the resume, else flag it."""
        if not value:
            return ""
        return value if _words_present(value, words) else f"TODO check: {value}"

    def bullet_ok(b: str) -> bool:
        return not guard.check(b, text, text)

    b = raw.get("basics") if isinstance(raw.get("basics"), dict) else {}
    for k in ("first_name", "last_name", "location", "headline"):
        data["basics"][k] = fact(_str(b.get(k), 200))
    summary = _str(b.get("summary"), 1200)
    data["basics"]["summary"] = summary if summary and bullet_ok(summary) else ""
    email = _str(b.get("email"), 200)
    data["basics"]["email"] = email if email and fold(email) in folded else ""
    phone = _str(b.get("phone"), 40)
    digits = re.sub(r"\D", "", phone)
    data["basics"]["phone"] = phone if digits and digits in re.sub(r"\D", "", text) else ""
    for k in ("linkedin", "github", "portfolio"):
        url = _str(b.get(k), 300)
        core = re.sub(r"^https?://(www\.)?", "", url).rstrip("/").lower()
        data["basics"][k] = url if core and core in text.lower() else ""

    for e in raw.get("experience") or []:
        if not isinstance(e, dict):
            continue
        bullets = []
        for x in _strs(e.get("bullets")):
            if bullet_ok(x):
                bullets.append(x)
            else:
                dropped_bullets += 1
        data["experience"].append(
            {
                "company": fact(_str(e.get("company"), 160)) or "TODO company",
                "title": fact(_str(e.get("title"), 160)) or "TODO title",
                "start": _str(e.get("start"), 40),
                "end": _str(e.get("end"), 40),
                "location": fact(_str(e.get("location"), 120)),
                "bullets": bullets,
            }
        )
    for ed in raw.get("education") or []:
        if not isinstance(ed, dict):
            continue
        data["education"].append(
            {
                "school": fact(_str(ed.get("school"), 200)) or "TODO school",
                "degree": fact(_str(ed.get("degree"), 200)),
                "start": _str(ed.get("start"), 40),
                "end": _str(ed.get("end"), 40),
                "location": fact(_str(ed.get("location"), 120)),
                "grade": _str(ed.get("grade"), 60) if bullet_ok(_str(ed.get("grade"), 60)) else "",
                "details": [x for x in _strs(ed.get("details")) if bullet_ok(x)],
            }
        )
    for p in raw.get("projects") or []:
        if not isinstance(p, dict):
            continue
        bullets = []
        for x in _strs(p.get("bullets")):
            if bullet_ok(x):
                bullets.append(x)
            else:
                dropped_bullets += 1
        url = _str(p.get("url"), 300)
        core = re.sub(r"^https?://(www\.)?", "", url).rstrip("/").lower()
        data["projects"].append(
            {
                "name": fact(_str(p.get("name"), 160)) or "TODO project",
                "url": url if core and core in text.lower() else "",
                "tech": [t for t in _strs(p.get("tech"), 20) if _words_present(t, words)],
                "bullets": bullets,
            }
        )
    skills = raw.get("skills") if isinstance(raw.get("skills"), dict) else {}
    removed_skills = []
    for group, items in skills.items():
        key = re.sub(r"[^a-z0-9]+", "_", fold(str(group))).strip("_")[:40] or "core"
        keep = []
        for s in _strs(items, 60):
            (keep if _words_present(s, words) else removed_skills).append(s)
        if keep:
            data["skills"][key] = keep
    data["certifications"] = [x for x in _strs(raw.get("certifications")) if bullet_ok(x)]
    data["achievements"] = [x for x in _strs(raw.get("achievements")) if bullet_ok(x)]

    if dropped_bullets:
        notes.append(
            f"Dropped {dropped_bullets} line(s) the AI changed (numbers or names not in your resume)."
        )
    if removed_skills:
        notes.append(f"Dropped skills not found in your resume: {', '.join(removed_skills[:6])}")
    flagged = json.dumps(data).count("TODO check:")
    if flagged:
        notes.append(f"{flagged} value(s) didn't match your resume word for word; marked 'TODO check'.")
    return data, notes


def with_llm(text: str, llm: Any) -> Imported:
    raw = llm.complete_json(IMPORT_SYSTEM, f"RESUME\n{text[:MAX_TEXT_CHARS]}", max_tokens=4500)
    if not isinstance(raw, dict) or not raw:
        raise ImportFailed("the AI returned nothing usable")
    data, notes = verify(raw, text)
    if not data["experience"] and not data["projects"] and not data["education"]:
        raise ImportFailed("the AI couldn't find any experience, projects or education")
    return Imported(data, notes, True, text)


# --------------------------------------------------------------------------- #
# JSON Resume
# --------------------------------------------------------------------------- #


def from_json_resume(path: Path) -> Imported:
    try:
        src = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise ImportFailed(f"couldn't read {path}: {e}") from None
    if not isinstance(src, dict) or "basics" not in src:
        raise ImportFailed("that JSON isn't in JSON Resume format (https://jsonresume.org/schema)")
    data = _blank()
    b = src.get("basics") or {}
    name = _str(b.get("name"), 200).split()
    data["basics"].update(
        first_name=name[0] if name else "",
        last_name=" ".join(name[1:]),
        email=_str(b.get("email")),
        phone=_str(b.get("phone")),
        headline=_str(b.get("label")),
        summary=_str(b.get("summary"), 1200),
        portfolio=_str(b.get("url") or b.get("website")),
    )
    loc = b.get("location") or {}
    if isinstance(loc, dict):
        data["basics"]["location"] = ", ".join(
            x for x in (_str(loc.get("city")), _str(loc.get("region")), _str(loc.get("countryCode"))) if x
        )
    for prof in b.get("profiles") or []:
        net = fold(_str((prof or {}).get("network")))
        if net in ("linkedin", "github"):
            data["basics"][net] = _str(prof.get("url"))
    for w in src.get("work") or []:
        highlights = _strs(w.get("highlights"))
        if not highlights and w.get("summary"):
            highlights = [_str(w.get("summary"), 400)]
        data["experience"].append(
            {
                "company": _str(w.get("name") or w.get("company")) or "TODO company",
                "title": _str(w.get("position")) or "TODO title",
                "start": _str(w.get("startDate"), 40),
                "end": _str(w.get("endDate"), 40),
                "location": _str(w.get("location")),
                "bullets": highlights,
            }
        )
    for ed in src.get("education") or []:
        degree = " ".join(x for x in (_str(ed.get("studyType")), _str(ed.get("area"))) if x)
        data["education"].append(
            {
                "school": _str(ed.get("institution")) or "TODO school",
                "degree": degree,
                "start": _str(ed.get("startDate"), 40),
                "end": _str(ed.get("endDate"), 40),
                "location": "",
                "grade": _str(ed.get("score"), 60),
                "details": _strs(ed.get("courses")),
            }
        )
    for p in src.get("projects") or []:
        bullets = _strs(p.get("highlights")) or (
            [_str(p.get("description"), 400)] if p.get("description") else []
        )
        data["projects"].append(
            {
                "name": _str(p.get("name")) or "TODO project",
                "url": _str(p.get("url")),
                "tech": _strs(p.get("keywords"), 20),
                "bullets": bullets,
            }
        )
    for s in src.get("skills") or []:
        key = re.sub(r"[^a-z0-9]+", "_", fold(_str(s.get("name")) or "core")).strip("_") or "core"
        items = _strs(s.get("keywords"), 60) or ([_str(s.get("name"))] if s.get("name") else [])
        data["skills"].setdefault(key, []).extend(items)
    data["certifications"] = [_str(c.get("name")) for c in src.get("certificates") or [] if c.get("name")]
    data["achievements"] = [_str(a.get("title")) for a in src.get("awards") or [] if a.get("title")]
    return Imported(data, ["Imported from JSON Resume."], False, "")


# --------------------------------------------------------------------------- #
# Entry point + TOML output
# --------------------------------------------------------------------------- #


def import_resume(path: Path, llm: Any | None = None) -> Imported:
    path = Path(path)
    if path.suffix.lower() == ".json":
        return from_json_resume(path)
    text = extract_text(path)
    if llm is not None and getattr(llm, "enabled", False):
        try:
            return with_llm(text, llm)
        except Exception as e:  # any AI failure falls back to the rule-based parser
            res = heuristic(text)
            res.notes.insert(0, f"AI import failed ({e}); used the rule-based parser instead.")
            return res
    return heuristic(text)


_q = toml_str


def _arr(items: list[str], indent: str = "  ") -> str:
    if not items:
        return "[]"
    return "[\n" + "".join(f"{indent}{_q(x)},\n" for x in items) + "]"


def write_profile(imp: Imported, path: Path, source_name: str = "") -> Path | None:
    """Write profile.toml from an import. The new file is loaded once before it replaces
    anything, and the old one is kept as a dated backup. Returns the backup's path."""
    from datetime import datetime

    from offerhound.config import ConfigError, load_profile

    new = path.with_name(".profile-new.toml")
    new.write_text(render_profile(imp, source_name), encoding="utf-8")
    try:
        load_profile(new)
    except ConfigError as e:
        new.unlink(missing_ok=True)
        raise ImportFailed(
            f"the profile built from your resume didn't load ({e}). Your current profile wasn't changed."
        ) from None
    backup = None
    if path.exists():
        backup = path.with_name(f"profile.backup-{datetime.now():%Y%m%d-%H%M%S}.toml")
        path.replace(backup)
    new.replace(path)
    return backup


def render_profile(imp: Imported, source_name: str = "") -> str:
    d = imp.data
    b = d["basics"]
    w: list[str] = []
    a = w.append
    a("# Your profile: the ONLY source of truth about you.")
    a("# " + "-" * 78)
    a("# The AI is allowed to choose and rephrase what's here. It is never allowed to")
    a("# add anything that isn't. Every number, tool and company it writes gets checked")
    a("# against this file, so put your real wins here with real numbers.")
    if source_name:
        a("#")
        a(
            f"# Imported from {source_name}{' with AI (fact-checked against your resume)' if imp.used_llm else ''}."
        )
        for n in imp.notes:
            a(f"#   - {n}")
    a("# Fix anything marked TODO. `offerhound doctor` lists the ones left.")
    a("# This file stays on your computer. Never commit it.")
    a("# " + "-" * 78)
    a("")
    # top-level keys have to come before the first [table], or TOML files them under it
    a(f"certifications = {_arr(d['certifications'])}")
    a(f"achievements = {_arr(d['achievements'])}")
    a("")
    a("[basics]")
    for k, placeholder in (
        ("first_name", "TODO"),
        ("last_name", "TODO"),
        ("email", "TODO@example.com"),
        ("phone", "TODO +1 ..."),
        ("location", "TODO City, Country"),
        ("headline", ""),
        ("summary", ""),
        ("linkedin", ""),
        ("github", ""),
        ("portfolio", ""),
    ):
        a(f"{k} = {_q(b.get(k) or placeholder)}")
    a('current_company = ""   # used for "Current company" form fields')
    a("")
    a("# One block per role, most recent first. Bullets: action + what + result (with numbers).")
    if not d["experience"]:
        a("# [[experience]]")
        a('# company = "..."')
        a('# title = "..."')
        a('# start = "Mon YYYY"')
        a('# end = ""               # empty = Present')
        a('# bullets = ["..."]')
    for e in d["experience"]:
        a("")
        a("[[experience]]")
        for k in ("company", "title", "start", "end", "location"):
            a(f"{k} = {_q(e.get(k, ''))}")
        a(f"bullets = {_arr(e.get('bullets') or [])}")
    for ed in d["education"]:
        a("")
        a("[[education]]")
        for k in ("school", "degree", "start", "end", "location", "grade"):
            a(f"{k} = {_q(ed.get(k, ''))}")
        a(f"details = {_arr(ed.get('details') or [])}")
    a("")
    a("# Projects matter a lot early in your career. Add your best 2-4.")
    for p in d["projects"]:
        a("")
        a("[[projects]]")
        a(f"name = {_q(p.get('name', ''))}")
        a(f"url = {_q(p.get('url', ''))}")
        a(f"tech = {_arr(p.get('tech') or [])}")
        a(f"bullets = {_arr(p.get('bullets') or [])}")
    a("")
    a("[skills]")
    if not d["skills"]:
        a('core = []        # e.g. ["Python", "SQL", "Figma"]')
    for key, items in d["skills"].items():
        a(f"{key} = {_arr(items)}")
    a("")
    a(_ANSWERS_BLOCK)
    return "\n".join(w).rstrip() + "\n"


_ANSWERS_BLOCK = """# Answers to the questions every application asks. Used by the form copilot.
# Sensitive questions (gender, caste, religion, disability...) are NEVER auto-filled.
[answers]
work_authorization = "TODO e.g. Yes, I'm authorized to work in <country>."
sponsorship = "TODO e.g. No, I don't need sponsorship."
start_date = "TODO e.g. Two weeks after an offer"
notice_period = "TODO e.g. None"
expected_compensation = ""   # leave empty to always answer this yourself
relocation = "TODO e.g. Open to relocating for the right role"
how_did_you_hear = "Company careers page"

# Exact question text -> your answer. Matched case-insensitively.
[answers.custom]
# "Why do you want to work here?" = "..."
"""
