from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from offerhound.config import Paths, load_config, load_profile
from offerhound.db import DB

FIXTURES = Path(__file__).parent / "fixtures"
_PH = re.compile(r"^@@(ISO|DATE|EPOCH|MS):(-?\d+)@@$")


def _resolve(value):
    if isinstance(value, list):
        return [_resolve(v) for v in value]
    if isinstance(value, dict):
        return {k: _resolve(v) for k, v in value.items()}
    if isinstance(value, str):
        m = _PH.match(value)
        if m:
            kind, days = m.group(1), int(m.group(2))
            dt = datetime.now(UTC) + timedelta(days=days)
            return {
                "ISO": dt.replace(microsecond=0).isoformat(),
                "DATE": dt.date().isoformat(),
                "EPOCH": int(dt.timestamp()),
                "MS": int(dt.timestamp() * 1000),
            }[kind]
    return value


def load_fixture(name: str):
    """Fixtures store dates relative to 'now' so tests never rot."""
    return _resolve(json.loads((FIXTURES / name).read_text(encoding="utf-8")))


TEST_CONFIG = """
[[tracks]]
name = "Gaming growth & content"
weight = 1.0
title_keywords = ["growth", "marketing", "content", "community", "social media", "writer", "lead generation"]
description_keywords = ["gaming", "games", "esports", "discord", "youtube", "linkedin", "community", "creators",
                        "engagement", "impressions", "analytics", "content calendar", "sales navigator"]

[[tracks]]
name = "Cybersecurity"
weight = 0.8
title_keywords = ["security", "cyber", "soc", "anti-cheat"]
description_keywords = ["threat intelligence", "python", "linux", "wireshark", "anti-cheat"]

[[tracks]]
name = "Software engineering"
weight = 0.7
title_keywords = ["software", "developer", "engineer", "backend"]
description_keywords = ["python", "api"]

[search]
max_age_days = 30
max_years_experience = 1
exclude_title = ["senior", "sr", "lead", "principal", "director", "head", "manager"]
exclude_title_exceptions = ["lead generation", "community manager"]

[search.location]
remote = true
hybrid = true
remote_regions_ok = ["india", "asia", "apac", "worldwide", "anywhere", "global"]
onsite = ["delhi", "new delhi", "ncr", "noida", "greater noida", "gurugram", "gurgaon"]
reject_phrases = ["must be located in the united states", "us citizens only"]

[scoring]
min_score = 45
industry_keywords = ["game", "games", "gaming", "esports", "discord", "twitch", "steam"]

[llm]
provider = "none"

[[companies]]
name = "KRAFTON India"
ats = "greenhouse"
slug = "kraftonindia"
industry = true

[[companies]]
name = "Dream Sports"
ats = "lever"
slug = "dreamsports"
industry = true

[boards.himalayas]
enabled = true
queries = ["community"]
country = "IN"
max_pages = 1

[boards.remoteok]
enabled = true
tags = ["marketing"]

[boards.remotive]
enabled = true

[apply]
resume_pdf = false
"""

TEST_PROFILE = """
[basics]
first_name = "Aarav"
last_name = "Test"
email = "aarav@example.com"
phone = "+91 90000 00000"
location = "Greater Noida, India"
headline = "Growth & content for gaming brands"
summary = "Growth strategist who ran LinkedIn content for a gaming agency. CS undergrad specialising in cybersecurity."
linkedin = "https://linkedin.com/in/aarav-test"
portfolio = "https://aarav.example"
current_company = "Brands Built Right"

[[experience]]
company = "Brands Built Right"
title = "Growth Strategist"
start = "Aug 2026"
end = ""
location = "Remote"
bullets = [
  "Ran the founder's LinkedIn end to end: wrote 77+ organic posts reaching 194,607 impressions in about 15 weeks",
  "Researched gaming studios and publishers to build ICP lists with LinkedIn Sales Navigator",
  "Built outreach sequences in Dripify and wrote personalised cold messages to studio decision-makers",
  "Picked up a Python side project to automate lead research",
]

[[education]]
school = "Bennett University"
degree = "B.Tech, Computer Science (Cyber Security)"
start = "2025"
end = "2029"

[skills]
core = ["Content strategy", "LinkedIn ghostwriting", "Community management"]
tools = ["LinkedIn Sales Navigator", "Dripify", "Canva"]
technical = ["Python", "Linux"]

[answers]
work_authorization = "Yes, I'm authorized to work in India."
sponsorship = "No"
start_date = "Immediately"
how_did_you_hear = "Company careers page"

[answers.custom]
"Why do you want to work in gaming?" = "I've spent months researching gaming studios and writing for a gaming agency, and I want to build communities around games."
"""


@pytest.fixture
def home(tmp_path: Path) -> Paths:
    paths = Paths(tmp_path)
    paths.config.write_text(TEST_CONFIG, encoding="utf-8")
    paths.profile.write_text(TEST_PROFILE, encoding="utf-8")
    return paths


@pytest.fixture
def cfg(home: Paths):
    return load_config(home.config)


@pytest.fixture
def profile(home: Paths):
    return load_profile(home.profile)


@pytest.fixture
def db():
    d = DB(":memory:")
    yield d
    d.close()


class FakeLLM:
    """Scriptable stand-in for the real client."""

    def __init__(self, replies=None, json_replies=None):
        self.replies = list(replies or [])
        self.json_replies = list(json_replies or [])
        self.calls = []
        self.enabled = True
        self.configured = True
        self.is_shared = False

    def complete(self, system, user, max_tokens=1500):
        self.calls.append((system, user))
        return self.replies.pop(0) if self.replies else "NEEDS_HUMAN"

    def complete_json(self, system, user, max_tokens=1500):
        self.calls.append((system, user))
        return self.json_replies.pop(0) if self.json_replies else {}


@pytest.fixture
def fake_llm():
    return FakeLLM


@pytest.fixture(scope="session")
def channel():
    """A Chromium that Playwright can start here ("" is its own build). Skips the test if there's none."""
    sync_api = pytest.importorskip("playwright.sync_api")
    from offerhound import browser

    try:
        with sync_api.sync_playwright() as p:
            b, channel = browser.launch(p, "", headless=True)
            b.close()
    except Exception:
        pytest.skip("no launchable Chromium in this environment")
    return channel
