"""Render a tailored resume as clean, ATS-friendly HTML (and PDF via Playwright).

ATS-friendly means: single column, real text (no images of text), standard
section headings, no tables for layout, common fonts.
"""

from __future__ import annotations

import re
from html import escape
from pathlib import Path

from offerhound.config import Profile, real
from offerhound.tailor import Tailored, TailoredEntry

CSS = """
@page { size: A4; margin: 14mm 15mm; }
* { box-sizing: border-box; }
body { font-family: "Calibri", "Carlito", "Helvetica Neue", Arial, sans-serif; color: #111;
       font-size: 10.6pt; line-height: 1.38; margin: 0 auto; max-width: 780px; padding: 24px; }
@media print { body { padding: 0; } }
h1 { font-size: 21pt; margin: 0 0 2px; letter-spacing: .2px; }
.contact { font-size: 9.6pt; color: #333; margin-bottom: 10px; }
.contact a { color: #333; text-decoration: none; }
h2 { font-size: 10.4pt; text-transform: uppercase; letter-spacing: 1.2px; border-bottom: 1px solid #999;
     padding-bottom: 2px; margin: 14px 0 6px; }
.entry { margin-bottom: 8px; break-inside: avoid; }
.row { display: flex; justify-content: space-between; gap: 12px; }
.row b { font-weight: 700; }
.muted { color: #444; font-size: 9.8pt; white-space: nowrap; }
ul { margin: 3px 0 0 17px; padding: 0; }
li { margin: 1px 0; }
p { margin: 0; }
.skills span { white-space: nowrap; }
"""


def _link(url: str) -> str:
    if not url:
        return ""
    label = re.sub(r"^https?://(www\.)?", "", url).rstrip("/")
    return f'<a href="{escape(url)}">{escape(label)}</a>'


def _entry(e: TailoredEntry, *, project: bool = False) -> str:
    left = f"<b>{escape(e.heading)}</b>"
    if e.org:
        left += (
            f" &middot; {escape(e.org)}" if not project else f' <span class="muted">({escape(e.org)})</span>'
        )
    if project and e.url:
        left += f" &middot; {_link(e.url)}"
    right = " &middot; ".join(escape(x) for x in (e.location, e.dates) if x)
    bullets = "".join(f"<li>{escape(b)}</li>" for b in e.bullets if real(b))
    return (
        f'<div class="entry"><div class="row"><div>{left}</div><div class="muted">{right}</div></div>'
        f"<ul>{bullets}</ul></div>"
    )


def resume_html(profile: Profile, t: Tailored, title: str = "") -> str:
    b = profile.basics
    contact = [escape(real(x)) for x in (b.email, b.phone, b.location) if real(x)]
    contact += [_link(real(u)) for u in (b.linkedin, b.github, b.portfolio) if real(u)]
    parts = [
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
        f"<title>{escape(title or b.full_name + ' - Resume')}</title><style>{CSS}</style></head><body>",
        f"<h1>{escape(b.full_name)}</h1>",
        f"<div class='contact'>{' &nbsp;|&nbsp; '.join(contact)}</div>",
    ]
    if real(t.summary):
        parts.append(f"<h2>Summary</h2><p>{escape(real(t.summary))}</p>")
    if t.experience:
        parts.append("<h2>Experience</h2>" + "".join(_entry(e) for e in t.experience))
    if t.projects:
        parts.append("<h2>Projects</h2>" + "".join(_entry(p, project=True) for p in t.projects))
    if profile.education:
        parts.append("<h2>Education</h2>")
        for ed in profile.education:
            dates = f"{real(ed.start)} - {real(ed.end)}".strip(" -")
            right = " &middot; ".join(escape(x) for x in (real(ed.location), dates) if x)
            extra = f" &middot; {escape(real(ed.grade))}" if real(ed.grade) else ""
            details = "".join(f"<li>{escape(d)}</li>" for d in ed.details if real(d))
            parts.append(
                f'<div class="entry"><div class="row"><div><b>{escape(ed.degree)}</b> &middot; {escape(ed.school)}'
                f'{extra}</div><div class="muted">{right}</div></div>'
                + (f"<ul>{details}</ul>" if details else "")
                + "</div>"
            )
    if t.skills:
        parts.append(
            "<h2>Skills</h2><p class='skills'>"
            + ", ".join(f"<span>{escape(s)}</span>" for s in t.skills)
            + "</p>"
        )
    extras = profile.certifications + profile.achievements
    if extras:
        parts.append(
            "<h2>Certifications &amp; Achievements</h2><ul>"
            + "".join(f"<li>{escape(x)}</li>" for x in extras)
            + "</ul>"
        )
    parts.append("</body></html>")
    return "".join(parts)


def safe_filename(*parts: str) -> str:
    raw = "_".join(p for p in parts if p)
    return re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("_")[:120] or "resume"


def html_to_pdf(html_path: Path, pdf_path: Path, browser_channel: str = "") -> bool:
    """Render with headless Chromium (or installed Chrome/Edge). False if Playwright isn't installed."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    from offerhound import browser as browsers

    with sync_playwright() as p:
        browser, _channel = browsers.launch(p, browser_channel, headless=True)
        try:
            page = browser.new_page()
            page.goto(html_path.resolve().as_uri())
            page.pdf(path=str(pdf_path), format="A4", print_background=True, prefer_css_page_size=True)
        finally:
            browser.close()
    return True
