"""Loading and validating offerhound.toml, profile.toml and .env.

Typos in config files are one of the most common ways tools like this silently
break ("why is it finding nothing?"), so unknown keys are a hard error with a
"did you mean" suggestion instead of being ignored.
"""

from __future__ import annotations

import dataclasses
import difflib
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, get_type_hints

CONFIG_FILE = "offerhound.toml"
PROFILE_FILE = "profile.toml"
ENV_FILE = ".env"


class ConfigError(Exception):
    pass


def real(value: str | None) -> str:
    """A profile value, or "" if it's still a TODO placeholder. Placeholders must
    never end up on a resume or typed into an application form."""
    v = (value or "").strip()
    return "" if "TODO" in v else v


# --------------------------------------------------------------------------- #
# Home directory layout
# --------------------------------------------------------------------------- #


@dataclass
class Paths:
    home: Path

    @property
    def config(self) -> Path:
        return self.home / CONFIG_FILE

    @property
    def profile(self) -> Path:
        return self.home / PROFILE_FILE

    @property
    def env(self) -> Path:
        return self.home / ENV_FILE

    @property
    def db(self) -> Path:
        return self.home / "data" / "offerhound.db"

    @property
    def output(self) -> Path:
        return self.home / "output"

    @property
    def browser_profile(self) -> Path:
        return self.home / "data" / "browser-profile"

    def job_dir(self, job_id: str) -> Path:
        if not job_id.isalnum():  # job ids are hex; refuse anything path-like
            raise ValueError("invalid job id")
        return self.output / job_id


def resolve_home(arg: str | None = None) -> Paths:
    raw = arg or os.environ.get("OFFERHOUND_HOME") or str(Path.home() / "offerhound")
    return Paths(Path(raw).expanduser().resolve())


def load_env(path: Path) -> None:
    """Minimal .env loader. Never overrides variables already set."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


# --------------------------------------------------------------------------- #
# Generic dataclass builder with strict key checking
# --------------------------------------------------------------------------- #


def _build(cls: type, data: dict[str, Any] | None, where: str) -> Any:
    data = dict(data or {})
    hints = get_type_hints(cls)
    fields = {f.name: f for f in dataclasses.fields(cls)}
    unknown = [k for k in data if k not in fields]
    if unknown:
        msgs = []
        for k in unknown:
            close = difflib.get_close_matches(k, list(fields), n=1)
            msgs.append(f"'{k}'" + (f" (did you mean '{close[0]}'?)" if close else ""))
        raise ConfigError(f"Unknown key(s) in [{where}]: {', '.join(msgs)}")

    kwargs: dict[str, Any] = {}
    for name, value in data.items():
        hint = hints[name]
        sub = _dataclass_from_hint(hint)
        list_sub = _list_dataclass_from_hint(hint)
        if sub is not None:
            if not isinstance(value, dict):
                raise ConfigError(f"[{where}.{name}] must be a table")
            kwargs[name] = _build(sub, value, f"{where}.{name}")
        elif list_sub is not None:
            if not isinstance(value, list):
                raise ConfigError(f"{where}.{name} must be a list of tables ([[{name}]])")
            kwargs[name] = [_build(list_sub, v, f"{where}.{name}[{i}]") for i, v in enumerate(value)]
        else:
            kwargs[name] = _coerce(value, hint, f"{where}.{name}")
    try:
        return cls(**kwargs)
    except TypeError as e:
        raise ConfigError(f"[{where}] {e}") from None


def _dataclass_from_hint(hint: Any) -> type | None:
    return hint if dataclasses.is_dataclass(hint) else None


def _list_dataclass_from_hint(hint: Any) -> type | None:
    args = getattr(hint, "__args__", ())
    if getattr(hint, "__origin__", None) is list and args and dataclasses.is_dataclass(args[0]):
        return args[0]
    return None


def _coerce(value: Any, hint: Any, where: str) -> Any:
    origin = getattr(hint, "__origin__", None)
    if hint is bool and not isinstance(value, bool):
        raise ConfigError(f"{where} must be true or false")
    if hint is int and (not isinstance(value, int) or isinstance(value, bool)):
        raise ConfigError(f"{where} must be a whole number")
    if hint is float and not isinstance(value, int | float):
        raise ConfigError(f"{where} must be a number")
    if hint is str and not isinstance(value, str):
        raise ConfigError(f"{where} must be text in quotes")
    if origin is list:
        if not isinstance(value, list):
            raise ConfigError(f'{where} must be a list like ["a", "b"]')
        if hint.__args__ and hint.__args__[0] is str and not all(isinstance(v, str) for v in value):
            raise ConfigError(f"{where} must be a list of strings")
    if origin is dict and not isinstance(value, dict):
        raise ConfigError(f"{where} must be a table")
    return value


def _read_toml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"{path} not found. Run `offerhound init` first.")
    try:
        with path.open("rb") as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path.name} is not valid TOML: {e}") from None


# --------------------------------------------------------------------------- #
# offerhound.toml
# --------------------------------------------------------------------------- #


@dataclass
class Track:
    name: str
    weight: float = 1.0
    title_keywords: list[str] = field(default_factory=list)
    description_keywords: list[str] = field(default_factory=list)


@dataclass
class LocationRules:
    remote: bool = True
    hybrid: bool = True
    # A remote job restricted to regions must include one of these to pass.
    remote_regions_ok: list[str] = field(default_factory=lambda: ["worldwide", "anywhere", "global"])
    # On-site / hybrid jobs must be in one of these places.
    onsite: list[str] = field(default_factory=list)
    # If a job says any of these, it is out no matter what.
    reject_phrases: list[str] = field(default_factory=list)


@dataclass
class SearchRules:
    max_age_days: int = 30
    max_years_experience: int = 1
    exclude_title: list[str] = field(default_factory=list)
    exclude_title_exceptions: list[str] = field(default_factory=list)
    level_keywords: list[str] = field(
        default_factory=lambda: [
            "intern",
            "internship",
            "trainee",
            "apprentice",
            "graduate",
            "entry level",
            "entry-level",
            "junior",
            "fresher",
            "new grad",
            "campus",
        ]
    )
    location: LocationRules = field(default_factory=LocationRules)


@dataclass
class Scoring:
    min_score: int = 45
    industry_keywords: list[str] = field(default_factory=list)
    industry_bonus: int = 12
    level_bonus: int = 8
    skills_bonus_max: int = 8


@dataclass
class LLMConfig:
    provider: str = "none"  # none | openai_compatible | anthropic
    base_url: str = ""
    model: str = ""
    api_key_env: str = "OFFERHOUND_API_KEY"
    temperature: float = 0.2
    timeout_seconds: int = 120
    max_scores_per_run: int = 25
    min_keyword_score_for_llm: int = 35

    def api_key(self) -> str:
        return os.environ.get(self.api_key_env, "") if self.api_key_env else ""


@dataclass
class Company:
    name: str
    ats: str = "auto"  # auto | greenhouse | lever | ashby | smartrecruiters | workable
    slug: str = ""
    industry: bool = False  # counts as "your industry" for the scoring bonus
    enabled: bool = True


@dataclass
class HimalayasBoard:
    enabled: bool = True
    queries: list[str] = field(default_factory=list)
    country: str = ""
    max_pages: int = 2


@dataclass
class RemoteOKBoard:
    enabled: bool = True
    tags: list[str] = field(default_factory=list)


@dataclass
class RemotiveBoard:
    enabled: bool = True
    categories: list[str] = field(default_factory=list)


@dataclass
class Boards:
    himalayas: HimalayasBoard = field(default_factory=HimalayasBoard)
    remoteok: RemoteOKBoard = field(default_factory=RemoteOKBoard)
    remotive: RemotiveBoard = field(default_factory=RemotiveBoard)


@dataclass
class Notify:
    min_score: int = 70
    discord_webhook_env: str = "OFFERHOUND_DISCORD_WEBHOOK"
    telegram_bot_token_env: str = "OFFERHOUND_TELEGRAM_TOKEN"  # noqa: S105 - env var name, not a secret
    telegram_chat_id_env: str = "OFFERHOUND_TELEGRAM_CHAT_ID"


@dataclass
class ApplyConfig:
    # "" = Playwright's bundled Chromium. "chrome" / "msedge" = your installed browser.
    browser_channel: str = ""
    follow_up_days: int = 7
    ghost_after_days: int = 30
    resume_pdf: bool = True


@dataclass
class Config:
    search: SearchRules = field(default_factory=SearchRules)
    scoring: Scoring = field(default_factory=Scoring)
    llm: LLMConfig = field(default_factory=LLMConfig)
    tracks: list[Track] = field(default_factory=list)
    companies: list[Company] = field(default_factory=list)
    boards: Boards = field(default_factory=Boards)
    notify: Notify = field(default_factory=Notify)
    apply: ApplyConfig = field(default_factory=ApplyConfig)

    def validate(self) -> None:
        if self.llm.provider not in {"none", "openai_compatible", "anthropic"}:
            raise ConfigError("llm.provider must be one of: none, openai_compatible, anthropic")
        if self.llm.provider != "none" and not self.llm.model:
            raise ConfigError("llm.model is required when an LLM provider is set")
        if self.llm.provider == "openai_compatible" and not self.llm.base_url:
            raise ConfigError("llm.base_url is required for openai_compatible (see README for examples)")
        valid_ats = {"auto", "greenhouse", "lever", "ashby", "smartrecruiters", "workable"}
        for c in self.companies:
            if c.ats not in valid_ats:
                raise ConfigError(f"company '{c.name}': ats must be one of {sorted(valid_ats)}")
            if c.ats != "auto" and not c.slug:
                raise ConfigError(f"company '{c.name}': slug is required when ats = '{c.ats}'")
        if not self.tracks:
            raise ConfigError("Add at least one [[tracks]] block describing the roles you want.")
        for t in self.tracks:
            if not t.title_keywords:
                raise ConfigError(f"track '{t.name}' needs title_keywords")
            if not 0 < t.weight <= 1.5:
                raise ConfigError(f"track '{t.name}': weight must be between 0 and 1.5")
        if not 0 <= self.scoring.min_score <= 100:
            raise ConfigError("scoring.min_score must be 0-100")


def load_config(path: Path) -> Config:
    cfg = _build(Config, _read_toml(path), "offerhound.toml")
    cfg.validate()
    return cfg


# --------------------------------------------------------------------------- #
# profile.toml
# --------------------------------------------------------------------------- #


@dataclass
class Basics:
    first_name: str
    last_name: str
    email: str = ""
    phone: str = ""
    location: str = ""
    headline: str = ""
    summary: str = ""
    linkedin: str = ""
    github: str = ""
    portfolio: str = ""
    twitter: str = ""
    current_company: str = ""

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


@dataclass
class Experience:
    company: str
    title: str
    start: str = ""
    end: str = ""
    location: str = ""
    url: str = ""
    bullets: list[str] = field(default_factory=list)


@dataclass
class Education:
    school: str
    degree: str = ""
    start: str = ""
    end: str = ""
    location: str = ""
    grade: str = ""
    details: list[str] = field(default_factory=list)


@dataclass
class Project:
    name: str
    url: str = ""
    tech: list[str] = field(default_factory=list)
    bullets: list[str] = field(default_factory=list)


@dataclass
class Answers:
    work_authorization: str = ""
    sponsorship: str = ""
    start_date: str = ""
    notice_period: str = ""
    expected_compensation: str = ""
    relocation: str = ""
    how_did_you_hear: str = ""
    custom: dict[str, str] = field(default_factory=dict)


@dataclass
class Profile:
    basics: Basics
    experience: list[Experience] = field(default_factory=list)
    education: list[Education] = field(default_factory=list)
    projects: list[Project] = field(default_factory=list)
    skills: dict[str, list[str]] = field(default_factory=dict)
    certifications: list[str] = field(default_factory=list)
    achievements: list[str] = field(default_factory=list)
    answers: Answers = field(default_factory=Answers)

    # ----- helpers --------------------------------------------------------- #
    def all_skills(self) -> list[str]:
        seen: dict[str, str] = {}
        for items in self.skills.values():
            for s in items:
                seen.setdefault(s.lower(), s)
        return list(seen.values())

    def bullets(self) -> list[tuple[str, str, str]]:
        """(bullet_id, text, where) for every bullet. Ids are stable per position."""
        out: list[tuple[str, str, str]] = []
        for i, exp in enumerate(self.experience):
            for j, b in enumerate(exp.bullets):
                out.append((f"e{i}b{j}", b, f"{exp.title} @ {exp.company}"))
        for i, prj in enumerate(self.projects):
            for j, b in enumerate(prj.bullets):
                out.append((f"p{i}b{j}", b, f"project: {prj.name}"))
        return out

    def corpus(self) -> str:
        """Every fact in the profile as one string (for the anti-hallucination guard)."""
        parts: list[str] = []
        b = self.basics
        parts += [b.full_name, b.location, b.headline, b.summary, b.current_company]
        for e in self.experience:
            parts += [e.company, e.title, e.location, e.start, e.end, *e.bullets]
        for ed in self.education:
            parts += [ed.school, ed.degree, ed.location, ed.start, ed.end, ed.grade, *ed.details]
        for p in self.projects:
            parts += [p.name, *p.tech, *p.bullets]
        parts += self.all_skills() + self.certifications + self.achievements
        return "\n".join(x for x in parts if x)

    def todo_fields(self) -> list[str]:
        """Paths of any values still containing TODO placeholders."""
        hits: list[str] = []

        def walk(obj: Any, path: str) -> None:
            if isinstance(obj, str):
                if "TODO" in obj:
                    hits.append(path)
            elif isinstance(obj, list):
                for i, v in enumerate(obj):
                    walk(v, f"{path}[{i}]")
            elif isinstance(obj, dict):
                for k, v in obj.items():
                    walk(v, f"{path}.{k}")
            elif dataclasses.is_dataclass(obj):
                for f in dataclasses.fields(obj):
                    walk(getattr(obj, f.name), f"{path}.{f.name}" if path else f.name)

        walk(self, "")
        return hits


def load_profile(path: Path) -> Profile:
    data = _read_toml(path)
    # Older versions wrote these after [skills], which files them as skill groups.
    skills = data.get("skills")
    if isinstance(skills, dict):
        for key in ("certifications", "achievements"):
            if isinstance(skills.get(key), list) and not data.get(key):
                data[key] = skills.pop(key)
    if "basics" not in data:
        raise ConfigError("profile.toml needs a [basics] section with first_name and last_name")
    prof = _build(Profile, data, "profile.toml")
    if not prof.basics.first_name.strip():
        raise ConfigError("profile.toml: basics.first_name is empty")
    return prof
