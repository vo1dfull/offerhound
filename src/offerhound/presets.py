"""Presets that turn a few answers into a working offerhound.toml.

Nobody should have to hand-write keyword lists before their first hunt. Pick
roles, a level, where you are, and (optionally) an industry; this module
builds the tracks, filters, board queries and a list of verified company
boards. The result is plain, commented TOML you can keep tuning.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from offerhound.companies import COMPANIES

# --------------------------------------------------------------------------- #
# Roles
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Role:
    key: str
    name: str
    title_keywords: tuple[str, ...]
    description_keywords: tuple[str, ...]
    board_query: str  # Himalayas search phrase
    remoteok_tags: tuple[str, ...] = ()
    packs: tuple[str, ...] = ("tech",)


# fmt: off
ROLES: dict[str, Role] = {
    r.key: r
    for r in (
        Role(
            "software",
            "Software engineering",
            (
                "software", "developer", "engineer", "engineering", "backend", "back end", "back-end",
                "full stack", "full-stack", "fullstack", "sde", "swe", "programmer", "platform engineer",
                "application engineer", "python", "golang", "java", "rust",
            ),
            (
                "python", "javascript", "typescript", "java", "golang", "rust", "c++", "sql", "git",
                "api", "rest api", "graphql", "linux", "docker", "kubernetes", "aws", "gcp", "azure",
                "postgres", "microservices", "data structures", "algorithms", "testing",
            ),
            "software engineer",
            ("dev", "backend"),
            ("tech", "devtools"),
        ),
        Role(
            "frontend",
            "Frontend & web",
            (
                "frontend", "front end", "front-end", "web developer", "web engineer", "ui engineer",
                "javascript", "react", "design engineer", "creative developer",
            ),
            (
                "react", "next.js", "vue", "svelte", "angular", "typescript", "javascript", "css", "html",
                "tailwind", "accessibility", "web performance", "design systems", "figma", "animation",
            ),
            "frontend developer",
            ("frontend", "javascript"),
            ("tech", "devtools", "design"),
        ),
        Role(
            "mobile",
            "Mobile",
            ("mobile", "ios", "android", "flutter", "react native", "swift", "kotlin"),
            ("swift", "swiftui", "kotlin", "jetpack compose", "flutter", "dart", "react native", "xcode",
             "app store", "play store"),
            "mobile developer",
            ("mobile", "ios", "android"),
        ),
        Role(
            "data",
            "Data & analytics",
            (
                "data analyst", "data scientist", "data science", "analytics", "analyst", "data engineer",
                "business intelligence", "bi analyst", "insights", "quantitative", "statistician",
            ),
            (
                "sql", "python", "pandas", "excel", "tableau", "power bi", "looker", "dbt", "spark",
                "airflow", "statistics", "a/b testing", "experimentation", "bigquery", "snowflake",
                "dashboards", "machine learning",
            ),
            "data analyst",
            ("data", "analyst"),
            ("tech", "ai"),
        ),
        Role(
            "ml",
            "Machine learning & AI",
            (
                "machine learning", "ml engineer", "ml", "ai engineer", "applied ai", "ai researcher", "applied scientist",
                "research engineer", "research scientist", "deep learning", "nlp", "computer vision", "llm",
            ),
            (
                "pytorch", "tensorflow", "jax", "transformers", "llm", "rag", "fine-tuning", "embeddings",
                "computer vision", "nlp", "python", "cuda", "mlops", "evaluation", "hugging face",
            ),
            "machine learning engineer",
            ("machine learning", "ai"),
            ("ai", "tech"),
        ),
        Role(
            "devops",
            "DevOps, SRE & cloud",
            (
                "devops", "sre", "site reliability", "reliability", "infrastructure", "platform",
                "cloud engineer", "cloud", "systems engineer", "network engineer", "systems administrator",
                "sysadmin",
            ),
            (
                "kubernetes", "docker", "terraform", "aws", "gcp", "azure", "linux", "ci/cd", "ansible",
                "prometheus", "grafana", "observability", "networking", "bash", "on-call",
            ),
            "devops engineer",
            ("devops", "sysadmin"),
            ("tech", "devtools"),
        ),
        Role(
            "security",
            "Cybersecurity",
            (
                "security", "cyber", "cybersecurity", "soc", "appsec", "application security", "pentest",
                "pentester", "penetration", "threat", "infosec", "vulnerability", "red team", "blue team",
                "grc", "detection", "incident response", "trust and safety", "fraud", "anti-cheat",
            ),
            (
                "siem", "incident response", "owasp", "burp", "nmap", "wireshark", "splunk", "edr",
                "vulnerability", "threat intelligence", "malware", "linux", "python", "network security",
                "cloud security", "ctf", "iso 27001", "soc 2", "phishing", "risk",
            ),
            "security engineer",
            ("security",),
            ("security",),
        ),
        Role(
            "qa",
            "QA & test automation",
            ("qa", "quality assurance", "quality engineer", "test engineer", "sdet", "automation engineer",
             "tester", "testing"),
            ("selenium", "playwright", "cypress", "test automation", "manual testing", "regression",
             "api testing", "postman", "jest", "pytest", "test cases"),
            "qa engineer",
            ("qa",),
        ),
        Role(
            "product",
            "Product management",
            ("product manager", "product management", "product owner", "associate product manager", "apm",
             "product analyst", "technical program manager", "program manager"),
            ("roadmap", "user research", "prd", "stakeholders", "metrics", "a/b testing", "discovery",
             "prioritization", "agile", "jira", "sql", "experimentation", "go-to-market"),
            "product manager",
            ("product",),
        ),
        Role(
            "design",
            "Product & UX design",
            ("designer", "design", "ux", "ui", "product design", "visual design", "interaction design",
             "ux research", "ux researcher", "motion designer", "graphic designer", "brand designer"),
            ("figma", "prototyping", "user research", "design systems", "wireframes", "usability",
             "interaction design", "accessibility", "portfolio", "adobe", "motion", "illustration"),
            "product designer",
            ("design",),
            ("design", "tech"),
        ),
        Role(
            "marketing",
            "Marketing, growth & content",
            (
                "marketing", "growth", "content", "community", "social media", "creator", "influencer",
                "brand", "copywriter", "copywriting", "seo", "communications", "pr", "writer",
                "lifecycle", "email marketing", "performance marketing", "user acquisition",
                "go-to-market", "partnerships", "demand generation",
            ),
            (
                "content strategy", "social media", "seo", "analytics", "engagement", "campaigns",
                "copywriting", "community management", "email", "paid ads", "google analytics", "hubspot",
                "linkedin", "youtube", "tiktok", "instagram", "creators", "brand",
            ),
            "marketing",
            ("marketing", "content"),
            ("marketing", "tech"),
        ),
        Role(
            "sales",
            "Sales & business development",
            ("sales", "business development", "account executive", "sdr", "bdr", "account manager",
             "partnerships", "lead generation", "inside sales", "revenue"),
            ("pipeline", "crm", "salesforce", "hubspot", "outbound", "prospecting", "quota", "b2b", "saas",
             "negotiation", "lead generation", "cold outreach"),
            "sales",
            ("sales",),
            ("tech", "marketing"),
        ),
        Role(
            "support",
            "Customer success & support",
            ("customer success", "customer support", "support engineer", "technical support",
             "customer experience", "support specialist", "solutions engineer", "implementation",
             "onboarding specialist"),
            ("zendesk", "intercom", "customer success", "onboarding", "troubleshooting", "saas", "tickets",
             "retention", "csat", "documentation"),
            "customer success",
            ("customer support", "support"),
        ),
        Role(
            "ops",
            "Operations & strategy",
            ("operations", "business operations", "bizops", "strategy", "business analyst", "project manager",
             "chief of staff", "program coordinator", "revenue operations", "revops"),
            ("excel", "sql", "process", "stakeholders", "forecasting", "planning", "reporting", "okrs",
             "project management", "notion", "jira"),
            "operations",
            ("operations",),
        ),
    )
}


# --------------------------------------------------------------------------- #
# Experience levels
# --------------------------------------------------------------------------- #

_SENIOR_WORDS = [
    "senior", "sr", "lead", "principal", "staff", "director", "head", "vp", "vice president", "chief",
    "architect", "manager", "president", "expert", "intermediate", "iii", "iv",
]
_JUNIOR_WORDS = [
    "intern", "internship", "trainee", "apprentice", "apprenticeship", "graduate", "new grad", "fresher",
    "entry level", "entry-level", "junior", "jr", "campus", "student", "working student",
]

@dataclass(frozen=True)
class Level:
    key: str
    name: str
    max_years: int
    exclude_title: tuple[str, ...]
    exceptions: tuple[str, ...]
    level_keywords: tuple[str, ...]
    level_bonus: int
    query_suffix: str  # appended to board queries ("intern", "junior", "")


LEVELS: dict[str, Level] = {
    lv.key: lv
    for lv in (
        Level(
            "intern",
            "Internship",
            1,
            tuple(_SENIOR_WORDS),
            ("lead generation", "community manager", "social media manager", "content manager"),
            ("intern", "internship", "trainee", "apprentice", "co-op", "student", "summer"),
            10,
            "intern",
        ),
        Level(
            "entry",
            "New grad / entry level (0-2 years)",
            2,
            tuple(_SENIOR_WORDS),
            ("lead generation", "community manager", "social media manager", "content manager",
             "associate product manager", "account manager"),
            ("graduate", "new grad", "entry level", "entry-level", "junior", "jr", "associate", "fresher",
             "early career", "university", "campus"),
            8,
            "junior",
        ),
        Level(
            "junior",
            "Junior (1-3 years)",
            3,
            ("senior", "sr", "lead", "principal", "staff", "director", "head", "vp", "vice president",
             "chief", "architect"),
            ("lead generation",),
            ("junior", "jr", "associate", "ii", "early career"),
            6,
            "junior",
        ),
        Level(
            "mid",
            "Mid level (3-6 years)",
            6,
            ("intern", "internship", "trainee", "apprentice", "new grad", "graduate", "principal", "director",
             "head", "vp", "vice president", "chief"),
            (),
            ("ii", "iii", "mid-level", "mid level", "senior", "sr"),
            5,
            "",
        ),
        Level(
            "senior",
            "Senior (6+ years)",
            30,
            tuple(_JUNIOR_WORDS + ["associate"]),
            ("associate director", "associate principal"),
            ("senior", "sr", "staff", "lead", "principal", "head", "manager", "director", "architect"),
            6,
            "senior",
        ),
    )
}


# --------------------------------------------------------------------------- #
# Regions
# --------------------------------------------------------------------------- #

_WORLD = ["worldwide", "anywhere", "global", "remote worldwide"]
_US_ONLY = [
    "us citizens only", "must be a us citizen", "u.s. citizenship", "security clearance",
    "must reside in the us", "must be located in the united states", "authorized to work in the united states",
]
_UK_ONLY = ["right to work in the uk", "must be based in the uk"]
_EU_ONLY = ["eu work permit", "must be based in the eu", "eu citizens only"]


@dataclass(frozen=True)
class Region:
    key: str
    name: str
    remote_ok: tuple[str, ...]
    country_code: str  # Himalayas country filter ("" = no filter)
    cities: tuple[str, ...]  # suggested on-site cities (aliases included)
    reject: tuple[str, ...]
    company_tag: str = ""  # companies tagged with this get priority


REGIONS: dict[str, Region] = {
    r.key: r
    for r in (
        Region(
            "india",
            "India",
            ("india", "asia", "apac", "south asia", *_WORLD),
            "IN",
            ("bengaluru", "bangalore", "delhi", "new delhi", "delhi ncr", "ncr", "gurugram", "gurgaon",
             "noida", "mumbai", "pune", "hyderabad", "chennai"),
            (*_US_ONLY, *_UK_ONLY, *_EU_ONLY),
            "in",
        ),
        Region(
            "us",
            "United States",
            ("us", "usa", "u.s.", "united states", "north america", "americas", *_WORLD),
            "US",
            ("new york", "nyc", "san francisco", "bay area", "seattle", "austin", "boston", "los angeles",
             "chicago"),
            (*_UK_ONLY, *_EU_ONLY),
        ),
        Region(
            "canada",
            "Canada",
            ("canada", "north america", "americas", *_WORLD),
            "CA",
            ("toronto", "vancouver", "montreal", "ottawa", "waterloo", "calgary"),
            (*_US_ONLY, *_UK_ONLY, *_EU_ONLY),
        ),
        Region(
            "uk",
            "United Kingdom",
            ("uk", "united kingdom", "england", "scotland", "europe", "emea", *_WORLD),
            "GB",
            ("london", "manchester", "edinburgh", "cambridge", "bristol"),
            (*_US_ONLY,),
        ),
        Region(
            "europe",
            "Europe (EU)",
            ("europe", "eu", "emea", "germany", "france", "netherlands", "spain", "portugal", "ireland",
             "poland", "sweden", "denmark", "finland", "austria", "belgium", "italy", "czechia", *_WORLD),
            "",
            ("berlin", "munich", "amsterdam", "paris", "dublin", "barcelona", "madrid", "lisbon", "stockholm",
             "warsaw"),
            (*_US_ONLY, *_UK_ONLY),
        ),
        Region(
            "australia",
            "Australia / NZ",
            ("australia", "new zealand", "apac", "asia pacific", "oceania", *_WORLD),
            "AU",
            ("sydney", "melbourne", "brisbane", "auckland"),
            (*_US_ONLY, *_UK_ONLY, *_EU_ONLY),
        ),
        Region(
            "singapore",
            "Singapore / Southeast Asia",
            ("singapore", "southeast asia", "sea", "asia", "apac", *_WORLD),
            "SG",
            ("singapore",),
            (*_US_ONLY, *_UK_ONLY, *_EU_ONLY),
        ),
        Region(
            "anywhere",
            "Anywhere (remote, worldwide only)",
            tuple(_WORLD),
            "",
            (),
            (*_US_ONLY, *_UK_ONLY, *_EU_ONLY),
        ),
    )
}


# --------------------------------------------------------------------------- #
# Industries (optional focus: a scoring bonus + extra companies)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Industry:
    key: str
    name: str
    keywords: tuple[str, ...]
    pack: str


INDUSTRIES: dict[str, Industry] = {
    i.key: i
    for i in (
        Industry(
            "gaming",
            "Gaming & esports",
            ("game", "games", "gaming", "esports", "e-sports", "video game", "mobile game", "publisher",
             "twitch", "discord", "steam", "playstation", "xbox", "nintendo", "roblox", "unreal", "unity"),
            "gaming",
        ),
        Industry(
            "ai",
            "AI & machine learning",
            ("ai", "artificial intelligence", "machine learning", "llm", "llms", "generative ai", "genai",
             "foundation model", "foundation models", "inference"),
            "ai",
        ),
        Industry(
            "fintech",
            "Fintech & payments",
            ("fintech", "payments", "banking", "lending", "credit", "crypto", "trading", "brokerage",
             "upi", "neobank", "financial services"),
            "fintech",
        ),
        Industry(
            "security",
            "Security",
            ("cybersecurity", "threat detection", "zero trust", "security platform", "endpoint security",
             "siem", "security operations", "identity security"),
            "security",
        ),
        Industry(
            "devtools",
            "Developer tools & infrastructure",
            ("developer tools", "devtools", "developer platform", "developer experience", "open source",
             "sdk", "observability", "databases"),
            "devtools",
        ),
    )
}


# fmt: on


# --------------------------------------------------------------------------- #
# Building a config
# --------------------------------------------------------------------------- #


@dataclass
class Choices:
    roles: list[str] = field(default_factory=lambda: ["software"])
    level: str = "entry"
    region: str = "anywhere"
    cities: list[str] = field(default_factory=list)
    remote: bool = True
    hybrid: bool = True
    industry: str = ""
    max_companies: int = 40

    def validate(self) -> None:
        bad = [r for r in self.roles if r not in ROLES]
        if bad or not self.roles:
            raise ValueError(f"unknown role(s) {bad or '[]'}; pick from: {', '.join(ROLES)}")
        if self.level not in LEVELS:
            raise ValueError(f"unknown level '{self.level}'; pick from: {', '.join(LEVELS)}")
        if self.region not in REGIONS:
            raise ValueError(f"unknown region '{self.region}'; pick from: {', '.join(REGIONS)}")
        if self.industry and self.industry not in INDUSTRIES:
            raise ValueError(f"unknown industry '{self.industry}'; pick from: {', '.join(INDUSTRIES)}")
        if not self.remote and not self.cities:
            raise ValueError("with remote turned off, list at least one city you can work in")


def pick_companies(c: Choices) -> list[dict[str, object]]:
    """Verified boards relevant to the chosen roles/industry, local ones first."""
    wanted = {p for r in c.roles for p in ROLES[r].packs}
    industry_pack = INDUSTRIES[c.industry].pack if c.industry else ""
    if industry_pack:
        wanted.add(industry_pack)
    region_tag = REGIONS[c.region].company_tag

    def rank(item: tuple[int, dict[str, object]]) -> tuple[int, int, int]:
        i, co = item
        tags = set(co["tags"])  # type: ignore[arg-type]
        return (
            0 if industry_pack and industry_pack in tags else 1,
            0 if region_tag and region_tag in tags else 1,
            i,
        )

    hits = [(i, co) for i, co in enumerate(COMPANIES) if wanted & set(co["tags"])]  # type: ignore[arg-type]
    hits.sort(key=rank)
    out = []
    for _, co in hits[: c.max_companies]:
        out.append({**co, "industry": bool(industry_pack and industry_pack in co["tags"])})  # type: ignore[operator]
    return out


# Postings spell cities many ways; typing one should match the others.
CITY_ALIASES: dict[str, tuple[str, ...]] = {
    "bengaluru": ("bangalore",),
    "bangalore": ("bengaluru",),
    "gurugram": ("gurgaon",),
    "gurgaon": ("gurugram",),
    "delhi": ("new delhi", "delhi ncr", "ncr"),
    "new delhi": ("delhi", "delhi ncr", "ncr"),
    "delhi ncr": ("delhi", "new delhi", "ncr", "noida", "gurugram", "gurgaon"),
    "mumbai": ("bombay", "navi mumbai"),
    "chennai": ("madras",),
    "kolkata": ("calcutta",),
    "new york": ("nyc", "new york city", "brooklyn"),
    "nyc": ("new york", "new york city"),
    "san francisco": ("sf", "bay area", "san francisco bay area"),
    "bay area": ("san francisco", "palo alto", "mountain view", "san jose", "menlo park", "oakland"),
    "los angeles": ("la", "santa monica"),
    "washington": ("washington dc", "washington, dc", "dc"),
    "munich": ("muenchen", "münchen"),
    "cologne": ("koln", "köln"),
    "zurich": ("zürich",),
    "the hague": ("den haag",),
    "prague": ("praha",),
    "warsaw": ("warszawa",),
    "lisbon": ("lisboa",),
    "montreal": ("montréal",),
}
_ALIAS_ONLY = {"bangalore", "new delhi", "ncr", "gurgaon", "nyc", "bay area"}


def expand_cities(cities: list[str]) -> list[str]:
    out: list[str] = []
    for city in cities:
        c = city.strip().lower()
        if not c:
            continue
        for x in (c, *CITY_ALIASES.get(c, ())):
            if x not in out:
                out.append(x)
    return out


def city_examples(region: Region, n: int = 3) -> list[str]:
    out: list[str] = []
    for c in region.cities:
        # "delhi ncr" after "delhi" is the same place to a reader
        if c in _ALIAS_ONLY or any(c.startswith(o.lower() + " ") for o in out):
            continue
        out.append(c.title())
    return out[:n]


def _q(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def _list(items: list[str] | tuple[str, ...], indent: str = "  ", width: int = 96) -> str:
    """A TOML array, wrapped to a readable width."""
    if not items:
        return "[]"
    parts = [_q(x) for x in items]
    lines, cur = [], ""
    for p in parts:
        piece = p + ", "
        if len(indent) + len(cur) + len(piece) > width and cur:
            lines.append(indent + cur.rstrip())
            cur = ""
        cur += piece
    if cur:
        lines.append(indent + cur.rstrip())
    return "[\n" + "\n".join(lines) + "\n]"


def render_config(c: Choices) -> str:
    """The full offerhound.toml text for these choices."""
    c.validate()
    level = LEVELS[c.level]
    region = REGIONS[c.region]
    industry = INDUSTRIES.get(c.industry) if c.industry else None
    roles = [ROLES[r] for r in c.roles]

    out: list[str] = []
    w = out.append
    w("# offerhound config")
    w("# " + "-" * 78)
    w(f"# Generated by `offerhound init` for: {', '.join(r.name for r in roles)}")
    w(
        f"#   level: {level.name}  |  based in: {region.name}"
        + (f"  |  industry: {industry.name}" if industry else "")
    )
    w("# Everything below is yours to change. After editing, run:  offerhound score --rescore")
    w("# Unknown keys are an error (so typos never fail silently).")
    w("# " + "-" * 78)
    w("")
    w("# ============================== WHAT YOU WANT =================================")
    w("# Tracks = the kinds of roles you want. A job must hit at least one track's")
    w("# title_keywords to be considered. Weight 1.0 = top priority, lower = backup.")
    for i, r in enumerate(roles):
        weight = 1.0 if i == 0 else max(0.6, round(1.0 - 0.1 * i, 2))
        w("")
        w("[[tracks]]")
        w(f"name = {_q(r.name)}")
        w(f"weight = {weight}")
        w(f"title_keywords = {_list(r.title_keywords)}")
        w(f"description_keywords = {_list(r.description_keywords)}")

    w("")
    w("# ============================== HARD FILTERS ==================================")
    w("[search]")
    w("max_age_days = 30            # ignore postings older than this")
    w(
        f'max_years_experience = {level.max_years}     # "{level.max_years + 1}+ years experience" gets filtered out'
    )
    w(f"exclude_title = {_list(level.exclude_title)}")
    w("# Titles containing these are allowed even if they hit exclude_title above.")
    w(f"exclude_title_exceptions = {_list(level.exceptions)}")
    w("# Words that mark a role at your level (small scoring bonus).")
    w(f"level_keywords = {_list(level.level_keywords)}")
    w("")
    w("[search.location]")
    w(f"remote = {'true' if c.remote else 'false'}")
    w(f"hybrid = {'true' if c.hybrid else 'false'}")
    w("# Remote jobs limited to a region must mention one of these to pass.")
    w(f"remote_regions_ok = {_list(region.remote_ok)}")
    w("# On-site / hybrid jobs must be in one of these places. Empty = remote only.")
    cities = expand_cities(c.cities)
    if region.cities and not cities:
        w(f"# Suggestions for {region.name}: {', '.join(region.cities[:8])}")
    w(f"onsite = {_list(cities)}")
    w("# Anything that says these is out.")
    w(f"reject_phrases = {_list(region.reject)}")
    w("")
    w("# ================================ SCORING =====================================")
    w("[scoring]")
    w('min_score = 45          # below this a job is hidden (still visible under "Filtered out")')
    if industry:
        w("industry_bonus = 12     # bonus for jobs in your industry")
        w(f"industry_keywords = {_list(industry.keywords)}")
    else:
        w("industry_bonus = 0      # set a bonus + keywords to favour an industry, e.g. gaming or fintech")
        w("industry_keywords = []")
    w(f"level_bonus = {level.level_bonus}         # bonus when the title matches your level")
    w("skills_bonus_max = 8    # bonus when the job mentions skills from your profile")
    w("")
    w(_LLM_BLOCK)
    w("# ============================ WHERE TO LOOK ===================================")
    w("# Companies are pulled straight from their official job board API. These boards")
    w('# were verified when offerhound shipped; `offerhound discover "Name"` adds more.')
    w('# ats = "auto" (or leaving ats/slug out) finds the platform for you.')
    w("# industry = true gives the industry bonus. enabled = false pauses one.")
    for co in pick_companies(c):
        w("")
        w("[[companies]]")
        w(f"name = {_q(str(co['name']))}")
        w(f"ats = {_q(str(co['ats']))}")
        w(f"slug = {_q(str(co['slug']))}")
        if co.get("industry"):
            w("industry = true")
    w("")
    w("# Add your own dream companies like this:")
    w("# [[companies]]")
    w('# name = "Some Company"          # auto-discovered on first run')
    w("")
    w("# ============================ PUBLIC JOB BOARDS ===============================")
    w('# Official APIs only, polled gently. They ask for credit: offerhound shows "via X"')
    w("# on every job and links back to them.")
    queries: list[str] = []
    for r in roles:
        q = f"{r.board_query} {level.query_suffix}".strip()
        queries.append(q)
        if level.query_suffix:
            queries.append(r.board_query)
    if industry:
        queries.append(industry.keywords[2] if len(industry.keywords) > 2 else industry.key)
    w("")
    w("[boards.himalayas]")
    w("enabled = true")
    w(f"queries = {_list(list(dict.fromkeys(queries)))}")
    if region.country_code:
        w(f"country = {_q(region.country_code)}     # only jobs open to applicants in {region.name}")
    else:
        w('country = ""     # e.g. "DE" to only see jobs open to applicants in Germany')
    w("max_pages = 2")
    w("")
    tags = list(dict.fromkeys(t for r in roles for t in r.remoteok_tags))
    w("[boards.remoteok]")
    w("enabled = true")
    w(f"tags = {_list(tags)}")
    w("")
    w("[boards.remotive]")
    w("enabled = true")
    w("categories = []    # empty = their whole feed (it's small); filtered locally")
    w("")
    w(_TAIL_BLOCK)
    return "\n".join(out).rstrip() + "\n"


_LLM_BLOCK = """# =============================== AI (optional) ================================
# Without AI, offerhound still works: keyword scoring + reordering your real bullets.
# With AI, it also reads each job like a recruiter and rephrases bullets (fact-checked).
# AI turns on automatically once the API key below is in your .env file.
#
# Free option (no card): Groq. Get a key at https://console.groq.com/keys
[llm]
provider = "openai_compatible"
base_url = "https://api.groq.com/openai/v1"
model = "openai/gpt-oss-120b"
api_key_env = "OFFERHOUND_API_KEY"
max_scores_per_run = 25          # cost/rate-limit guard
min_keyword_score_for_llm = 35   # only AI-review jobs that already look relevant
#
# Other options (swap the three lines above):
#   Gemini:     base_url = "https://generativelanguage.googleapis.com/v1beta/openai/"  model = "gemini-flash-latest"
#   OpenAI:     base_url = "https://api.openai.com/v1"                                 model = "<model name>"
#   OpenRouter: base_url = "https://openrouter.ai/api/v1"                              model = "<provider/model>"
#   Ollama (local, free, private; a 7-8B model fits a 6GB GPU):
#               base_url = "http://localhost:11434/v1"   model = "llama3.1:8b"   (no key needed)
#   Claude:     provider = "anthropic"   model = "<claude model name>"   (base_url not needed)
#   No AI:      provider = "none"
"""

_TAIL_BLOCK = """# ============================== NOTIFICATIONS =================================
# Optional. Put the secrets in .env, never here.
[notify]
min_score = 70
discord_webhook_env = "OFFERHOUND_DISCORD_WEBHOOK"
telegram_bot_token_env = "OFFERHOUND_TELEGRAM_TOKEN"
telegram_chat_id_env = "OFFERHOUND_TELEGRAM_CHAT_ID"

# ================================ APPLYING ====================================
[apply]
# "" = Playwright's Chromium if installed, otherwise your Chrome / Edge.
# Force one with "chrome" or "msedge".
browser_channel = ""
follow_up_days = 7      # nudge you to follow up after this many days
ghost_after_days = 30   # auto-mark as ghosted after this many days of silence
resume_pdf = true"""
