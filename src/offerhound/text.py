"""Text utilities: HTML to text, normalization, keyword matching.

Everything here is pure and dependency-free so it is trivially testable.
"""

from __future__ import annotations

import html
import json
import re
import unicodedata
from html.parser import HTMLParser

_BLOCK_TAGS = {
    "p",
    "div",
    "br",
    "li",
    "ul",
    "ol",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "tr",
    "table",
    "section",
    "article",
    "header",
    "footer",
    "blockquote",
    "pre",
}
_SKIP_TAGS = {"script", "style", "noscript", "template", "svg"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def html_to_text(raw: str | None) -> str:
    """Convert (possibly entity-escaped) HTML into readable plain text.

    Greenhouse returns HTML that is itself entity-escaped (``&lt;p&gt;``), so we
    unescape first when the string looks escaped.
    """
    if not raw:
        return ""
    if "&lt;" in raw and "<" not in raw:
        raw = html.unescape(raw)
    parser = _TextExtractor()
    try:
        parser.feed(raw)
        parser.close()
    except Exception:  # malformed HTML should never crash a fetch
        return clean_whitespace(re.sub(r"<[^>]+>", " ", raw))
    return clean_whitespace("".join(parser.parts))


def toml_str(s: object) -> str:
    """A TOML basic string. json.dumps escapes every control character TOML forbids except
    DEL, which PDFs use for bullets often enough to matter."""
    return json.dumps(str(s), ensure_ascii=False).replace("\x7f", "\\u007f")


# Bullet glyphs that PDF and Word exports leave behind: DEL, symbol-font code points.
_GLYPH_BULLET = re.compile(r"^[ \t]*[\x7f∙·][ \t]*", re.M)
_INVISIBLE = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f-​-‍⁠﻿]")


def plain_chars(text: str) -> str:
    """Make extracted document text safe to parse: odd bullets become "•", page breaks
    become line breaks, and invisible characters go."""
    text = text.replace("\x0c", "\n")
    text = _GLYPH_BULLET.sub("• ", text)
    return _INVISIBLE.sub("", text)


def clean_whitespace(text: str) -> str:
    text = text.replace(" ", " ").replace("\r", "")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def fold(text: str) -> str:
    """Lowercase, strip accents, collapse whitespace. Used for matching."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text.lower()).strip()


def slug_key(text: str) -> str:
    """Aggressive normalization for dedup keys: letters/digits only."""
    text = fold(text)
    text = re.sub(r"\b(inc|llc|ltd|pvt|private|limited|gmbh|co|corp|corporation)\b\.?", " ", text)
    return re.sub(r"[^a-z0-9]+", "", text)


_phrase_cache: dict[str, re.Pattern[str]] = {}


def phrase_pattern(phrase: str) -> re.Pattern[str]:
    """Word-boundary pattern for a phrase. "ua" must not match "quality"."""
    pat = _phrase_cache.get(phrase)
    if pat is None:
        escaped = r"\s+".join(re.escape(p) for p in fold(phrase).split())
        pat = re.compile(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])")
        _phrase_cache[phrase] = pat
    return pat


def contains(text_folded: str, phrase: str) -> bool:
    """``text_folded`` must already be passed through :func:`fold`."""
    return bool(phrase_pattern(phrase).search(text_folded))


def matches(text_folded: str, phrases: list[str]) -> list[str]:
    return [p for p in phrases if contains(text_folded, p)]


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    return (cut[:space] if space > limit * 0.8 else cut).rstrip() + "..."
