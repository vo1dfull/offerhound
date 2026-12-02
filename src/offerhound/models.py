"""Core data types."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any

from offerhound.text import slug_key

# Order matters: this is the pipeline a job moves through.
STATUSES = (
    "new",  # just fetched, not scored yet
    "filtered",  # failed a hard filter (wrong location, too senior, ...)
    "matched",  # passed filters, scored, waiting for you
    "shortlisted",  # you want to apply
    "skipped",  # you said no
    "tailored",  # resume + answers generated, waiting for your review
    "applied",
    "interviewing",
    "offer",
    "rejected",
    "ghosted",
    "closed",  # posting disappeared before you applied
)
ACTIVE_STATUSES = ("matched", "shortlisted", "tailored")
PIPELINE_STATUSES = ("applied", "interviewing", "offer", "rejected", "ghosted")


@dataclass
class Job:
    source: str
    source_id: str
    company: str
    title: str
    location: str = ""
    remote: bool | None = None
    url: str = ""
    apply_url: str = ""
    description: str = ""
    posted_at: str | None = None  # ISO 8601 date or datetime
    employment_type: str = ""
    department: str = ""
    salary: str = ""
    attribution: str = ""  # credit some boards require, e.g. "via Remote OK"
    board: str = ""  # ATS board token / slug the job came from
    needs_detail: bool = False  # description must be fetched lazily
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def id(self) -> str:
        return hashlib.sha1(f"{self.source}:{self.source_id}".encode(), usedforsecurity=False).hexdigest()[
            :12
        ]

    @property
    def dedup_key(self) -> str:
        # Same role cross-posted on several boards collapses to one key.
        loc = "remote" if self.remote else slug_key(self.location.split(",")[0] if self.location else "")
        return f"{slug_key(self.company)}|{slug_key(self.title)}|{loc}"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["id"] = self.id
        d["dedup_key"] = self.dedup_key
        return d


# Sources that list a company's *entire* board in one response. A job missing
# from a fresh response really is closed, so we can mark it closed safely.
COMPLETE_BOARD_SOURCES = {"greenhouse", "lever", "ashby", "smartrecruiters", "workable"}

# When the same role shows up on a board and on the company ATS, keep the ATS
# copy: its apply link goes straight to the real form.
SOURCE_PRIORITY = {
    "greenhouse": 10,
    "lever": 10,
    "ashby": 10,
    "smartrecruiters": 9,
    "workable": 9,
    "manual": 8,
    "himalayas": 5,
    "remotive": 4,
    "remoteok": 4,
}
