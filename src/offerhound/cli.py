"""Command-line interface. `offerhound --help` for everything."""

from __future__ import annotations

import argparse
import csv
import getpass
import os
import re
import shlex
import subprocess
import sys
import textwrap
from datetime import datetime
from importlib import resources
from pathlib import Path
from typing import Any

from offerhound import __version__, presets, sources
from offerhound.config import (
    ConfigError,
    Paths,
    load_config,
    load_env,
    load_profile,
    resolve_home,
)
from offerhound.db import DB, now_iso
from offerhound.models import STATUSES

# --------------------------------------------------------------------------- #
# Pretty output (degrades gracefully on old Windows consoles / pipes)
# --------------------------------------------------------------------------- #
_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _COLOR else text


def ok(msg: str) -> None:
    print(f"  {_c('32', 'OK')}   {msg}")


def warn(msg: str) -> None:
    print(f"  {_c('33', '!!')}   {msg}")


def bad(msg: str) -> None:
    print(f"  {_c('31', 'XX')}   {msg}")


def score_badge(score: int | None) -> str:
    if score is None:
        return _c("90", " -- ")
    code = "32" if score >= 75 else "33" if score >= 55 else "90"
    return _c(code, f"{score:>3} ")


def _setup_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    if os.name == "nt" and _COLOR:
        os.system("")  # noqa: S605,S607 - enables ANSI colours in legacy Windows consoles


# --------------------------------------------------------------------------- #
# Context
# --------------------------------------------------------------------------- #


class Ctx:
    def __init__(self, home: str | None) -> None:
        self.paths: Paths = resolve_home(home)
        load_env(self.paths.env)
        self._hunter = None

    def hunter(self):  # noqa: ANN201
        if self._hunter is None:
            from offerhound.pipeline import Hunter

            cfg = load_config(self.paths.config)
            profile = load_profile(self.paths.profile)
            self._hunter = Hunter(self.paths, cfg, profile, DB(self.paths.db), log=lambda m: print(m))
        return self._hunter


def _find_job(h, ref: str) -> dict[str, Any]:  # noqa: ANN001
    job = h.db.find(ref.strip())
    if not job:
        raise ValueError(f"No single job matches '{ref}'. Use `offerhound list` to see ids.")
    return job


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# Setup wizard
# --------------------------------------------------------------------------- #


def _ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        answer = input(f"  {prompt}{suffix}: ").strip()
    except EOFError:
        return default
    return answer or default


def _pick(title: str, options: list[tuple[str, str]], default: list[str], multi: bool = False) -> list[str]:
    print(f"\n  {_c('1', title)}")
    width = max(len(label) for _, label in options) + 6
    cols = 2 if len(options) > 6 else 1
    rows = -(-len(options) // cols)
    for r in range(rows):
        line = ""
        for c in range(cols):
            i = r + c * rows
            if i < len(options):
                line += f"   {i + 1:>2}) {options[i][1]:<{width}}"
        print(line.rstrip())
    default_idx = ",".join(str(i) for i, (k, _) in enumerate(options, 1) if k in default)
    while True:
        raw = _ask("Pick one or more, e.g. 1,3" if multi else "Pick one", default_idx)
        try:
            picks = [int(x) for x in re.split(r"[,\s]+", raw) if x]
            keys = list(dict.fromkeys(options[i - 1][0] for i in picks if 1 <= i <= len(options)))
        except ValueError:
            keys = []
        if keys and (multi or len(keys) == 1):
            return keys
        warn("didn't catch that, type the number(s)")


def _guess_region() -> str:
    """A default based on the computer's time zone (only a suggestion)."""
    offset = datetime.now().astimezone().utcoffset()
    hours = offset.total_seconds() / 3600 if offset is not None else 0
    if hours == 5.5:
        return "india"
    if -10 <= hours <= -4:
        return "us"
    if hours == 0:
        return "uk"
    if 1 <= hours <= 3:
        return "europe"
    if hours in (7, 8):
        return "singapore"
    if 9.5 <= hours <= 13:
        return "australia"
    return "anywhere"


def _wizard(choices: presets.Choices) -> tuple[presets.Choices, str, str]:
    """Interactive questions. Returns (choices, api_key, resume_path)."""
    print(
        f"\n  {_c('1', 'Welcome to offerhound.')} A few questions and you're ready to hunt (about a minute)."
    )
    print("  Press Enter to accept the [default]. Everything can be changed later in plain text files.")
    choices.roles = _pick(
        "What kind of roles do you want?",
        [(k, r.name) for k, r in presets.ROLES.items()],
        choices.roles,
        multi=True,
    )
    choices.level = _pick(
        "Your experience level?", [(k, lv.name) for k, lv in presets.LEVELS.items()], [choices.level]
    )[0]
    choices.region = _pick(
        "Where are you based?", [(k, r.name) for k, r in presets.REGIONS.items()], [choices.region]
    )[0]
    region = presets.REGIONS[choices.region]
    remote = _ask("Open to remote roles? (Y/n)", "Y")
    choices.remote = not remote.lower().startswith("n")
    examples = presets.city_examples(region)
    hint = f", e.g. {', '.join(examples)}" if examples else ""
    while True:
        cities = _ask(
            f"Cities you could work on-site or hybrid in (comma-separated{hint}; blank = remote only)",
            ", ".join(choices.cities),
        )
        choices.cities = [c.strip() for c in cities.split(",") if c.strip()]
        if choices.remote or choices.cities:
            break
        warn("with remote off you need at least one city")
    choices.industry = _pick(
        "Any industry you'd love to work in? (gets a scoring bonus + extra companies)",
        [("", "No preference"), *[(k, i.name) for k, i in presets.INDUSTRIES.items()]],
        [choices.industry],
    )[0]

    print(f"\n  {_c('1', 'AI (optional, free)')}")
    print("  Without AI you get keyword scoring and resumes built from your real bullets.")
    print("  With a free Groq key, offerhound also reads each job like a recruiter and tailors wording")
    print("  (fact-checked, it can't invent anything). Get one in 30 seconds: https://console.groq.com/keys")
    try:
        key = getpass.getpass("  Paste your key, or press Enter to skip: ").strip()
    except (EOFError, KeyboardInterrupt):
        key = ""
    print(f"\n  {_c('1', 'Your resume (optional)')}")
    print("  offerhound can build your profile from the resume you already have.")
    resume = _ask("Path to your resume (PDF, DOCX, TXT, MD or JSON Resume), or Enter to skip", "")
    return choices, key, resume.strip().strip('"').strip("'")


def _write_env(path: Path, key: str) -> None:
    pkg = resources.files("offerhound") / "examples"
    text = (
        path.read_text(encoding="utf-8")
        if path.exists()
        else (pkg / "env.example").read_text(encoding="utf-8")
    )
    if re.search(r"^\s*OFFERHOUND_API_KEY\s*=", text, re.M):
        text = re.sub(r"^\s*OFFERHOUND_API_KEY\s*=.*$", f"OFFERHOUND_API_KEY={key}", text, flags=re.M)
    else:
        text = text.rstrip() + f"\nOFFERHOUND_API_KEY={key}\n"
    path.write_text(text, encoding="utf-8")
    os.environ["OFFERHOUND_API_KEY"] = key


def _import_into(ctx: Ctx, resume: str, use_ai: bool = True) -> bool:
    """Import a resume into profile.toml (backing up any existing one). True on success."""
    from offerhound import resume_import
    from offerhound.llm import LLM

    llm = None
    if use_ai:
        try:
            llm = LLM(load_config(ctx.paths.config).llm)
        except ConfigError:
            llm = None
    src = Path(resume).expanduser()
    print(
        f"\n  reading {src.name}"
        + (" with AI (every line is fact-checked)..." if llm and llm.enabled else "...")
    )
    try:
        imp = resume_import.import_resume(src, llm)
    except resume_import.ImportFailed as e:
        bad(str(e))
        return False
    if ctx.paths.profile.exists():
        backup = ctx.paths.profile.with_name(f"profile.backup-{datetime.now():%Y%m%d-%H%M%S}.toml")
        ctx.paths.profile.replace(backup)
        print(f"       (your previous profile was saved as {backup.name})")
    ctx.paths.profile.write_text(resume_import.render_profile(imp, src.name), encoding="utf-8")
    d = imp.data
    n_bullets = sum(len(e["bullets"]) for e in d["experience"]) + sum(
        len(p["bullets"]) for p in d["projects"]
    )
    n_skills = sum(len(v) for v in d["skills"].values())
    name = f"{d['basics']['first_name']} {d['basics']['last_name']}".strip() or "(name not found)"
    ok(
        f"profile.toml built from your resume: {name}, {len(d['experience'])} role(s), "
        f"{len(d['projects'])} project(s), {n_bullets} bullets, {n_skills} skills"
    )
    for n in imp.notes:
        print(f"       - {n}")
    return True


def _choices_from_args(args: argparse.Namespace) -> presets.Choices:
    c = presets.Choices()
    if args.roles:
        c.roles = [r.strip().lower() for r in args.roles.split(",") if r.strip()]
    if args.level:
        c.level = args.level
    c.region = args.region or c.region
    if args.cities:
        c.cities = [x.strip() for x in args.cities.split(",") if x.strip()]
    if args.no_remote:
        c.remote = False
    if args.no_hybrid:
        c.hybrid = False
    if args.industry:
        c.industry = "" if args.industry == "none" else args.industry
    return c


def cmd_init(ctx: Ctx, args: argparse.Namespace) -> int:
    home = ctx.paths.home
    home.mkdir(parents=True, exist_ok=True)
    choices = _choices_from_args(args)
    given = any(
        (args.roles, args.level, args.region, args.cities, args.industry, args.no_remote, args.resume)
    )
    interactive = sys.stdin.isatty() and not args.yes and not given
    key, resume = "", args.resume or ""
    if interactive:
        if ctx.paths.config.exists() and not args.force:
            warn(f"you already have a setup in {home}.")
            if not _ask("Start over and replace your config? (y/N)", "N").lower().startswith("y"):
                print("  kept everything. Edit it with: offerhound edit config")
                return 0
            args.force = True
        if not args.region:
            choices.region = _guess_region()
        choices, key, resume = _wizard(choices)
    try:
        choices.validate()
    except ValueError as e:
        bad(str(e))
        return 2

    created = []
    if ctx.paths.config.exists() and not args.force:
        warn(f"{ctx.paths.config.name} already exists, kept it (use --force to replace it)")
    else:
        ctx.paths.config.write_text(presets.render_config(choices), encoding="utf-8")
        created.append(ctx.paths.config.name)
    if not ctx.paths.env.exists():
        pkg = resources.files("offerhound") / "examples"
        ctx.paths.env.write_text((pkg / "env.example").read_text(encoding="utf-8"), encoding="utf-8")
        created.append(ctx.paths.env.name)
    if key:
        _write_env(ctx.paths.env, key)
    (home / ".gitignore").write_text("*\n", encoding="utf-8")  # this folder is private: never commit it
    DB(ctx.paths.db).close()
    for name in created:
        ok(f"created {home / name}")
    if key:
        ok("AI key saved to .env (AI scoring and tailoring are on)")

    imported = False
    if resume:
        if ctx.paths.profile.exists() and not args.force and not interactive:
            warn("profile.toml already exists; use `offerhound import-resume` to rebuild it from a resume")
        else:
            imported = _import_into(ctx, resume)
    if not ctx.paths.profile.exists():  # never overwrite a profile (resume imports back it up first)
        pkg = resources.files("offerhound") / "examples"
        ctx.paths.profile.write_text(
            (pkg / "profile.example.toml").read_text(encoding="utf-8"), encoding="utf-8"
        )
        ok(f"created {ctx.paths.profile}")

    n_companies = len(presets.pick_companies(choices))
    roles = ", ".join(presets.ROLES[r].name for r in choices.roles)
    summary = textwrap.dedent(f"""
      Set up for: {roles}
                  {presets.LEVELS[choices.level].name}, {presets.REGIONS[choices.region].name}
                  {n_companies} verified company boards + 3 remote job boards

      Next:
        1. {"Check" if imported else "Fill in"} your profile (your real facts: the AI can only use what's here)
             offerhound edit profile
        2. offerhound doctor      # checks everything, tells you what's missing
        3. offerhound run         # first hunt (takes a minute or two)
        4. offerhound dashboard   # review matches in your browser
    """)
    print(textwrap.indent(summary, "  "))
    return 0


def cmd_import_resume(ctx: Ctx, args: argparse.Namespace) -> int:
    if not ctx.paths.home.exists():
        bad("no offerhound folder yet. Run `offerhound init` first (it can import your resume too).")
        return 2
    if not _import_into(ctx, args.file, use_ai=not args.no_ai):
        return 1
    print(f"\n  Review it: offerhound edit profile   ({ctx.paths.profile})")
    print("  Then:      offerhound doctor\n")
    return 0


def cmd_edit(ctx: Ctx, args: argparse.Namespace) -> int:
    target = {"profile": ctx.paths.profile, "config": ctx.paths.config, "env": ctx.paths.env}[args.what]
    if not target.exists():
        bad(f"{target} doesn't exist yet. Run `offerhound init` first.")
        return 2
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    try:
        if editor:
            subprocess.run([*shlex.split(editor, posix=os.name != "nt"), str(target)], check=False)
        elif os.name == "nt":
            os.startfile(str(target))  # type: ignore[attr-defined]  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.run(["open", "-t", str(target)], check=False)
        else:
            subprocess.run(["xdg-open", str(target)], check=False)
    except OSError as e:
        bad(f"couldn't open an editor ({e}). The file is here: {target}")
        return 1
    print(f"  opened {target}")
    if args.what == "config":
        print("  after saving, re-score with: offerhound score --rescore")
    return 0


def cmd_doctor(ctx: Ctx, args: argparse.Namespace) -> int:  # noqa: C901
    problems = 0
    print(f"\n  offerhound {__version__} doctor   (home: {ctx.paths.home})\n")
    if sys.version_info >= (3, 11):  # noqa: UP036 - users may run an old interpreter
        ok(f"Python {sys.version.split()[0]}")
    else:
        bad("Python 3.11+ required")
        problems += 1

    try:
        cfg = load_config(ctx.paths.config)
        ok(f"offerhound.toml: {len(cfg.tracks)} track(s), {len(cfg.companies)} companies")
    except ConfigError as e:
        bad(str(e))
        return 1
    try:
        profile = load_profile(ctx.paths.profile)
        ok(
            f"profile.toml: {profile.basics.full_name}, {len(profile.bullets())} bullets, "
            f"{len(profile.all_skills())} skills"
        )
        todos = profile.todo_fields()
        if todos:
            warn(
                f"{len(todos)} TODO(s) left in profile.toml: {', '.join(todos[:6])}{' ...' if len(todos) > 6 else ''}"
            )
        for f in ("email", "phone"):
            if not getattr(profile.basics, f) or "TODO" in getattr(profile.basics, f):
                warn(f"basics.{f} is empty: the form copilot can't fill it")
        if len(profile.bullets()) < 3:
            warn("fewer than 3 bullets in your profile: tailoring has little to work with")
    except ConfigError as e:
        bad(str(e))
        return 1

    # Privacy: personal files should never live inside a git repo.
    for parent in [ctx.paths.home, *ctx.paths.home.parents]:
        if (parent / ".git").exists():
            gi = ctx.paths.home / ".gitignore"
            if gi.exists() and gi.read_text(encoding="utf-8").strip() == "*":
                ok("home is inside a git repo but fully git-ignored")
            else:
                bad(f"your home folder is inside a git repo ({parent}). Your profile could get committed!")
                problems += 1
            break

    from offerhound.llm import LLM, LLMError

    llm = LLM(cfg.llm)
    if not llm.configured:
        warn("no AI provider set: keyword scoring + no-AI tailoring only (works, just less smart)")
    elif not llm.enabled:
        warn(
            f"AI is configured ({cfg.llm.provider}) but {cfg.llm.api_key_env} isn't in {ctx.paths.env} yet: "
            "running without AI until you add it"
        )
    elif not args.offline:
        try:
            reply = llm.complete("Reply with exactly: OK", "ping", max_tokens=5)
            ok(f"AI: {cfg.llm.provider} / {cfg.llm.model} replied ({reply.strip()[:10]!r})")
        except LLMError as e:
            bad(f"AI: {e}")
            problems += 1

    try:
        import playwright  # noqa: F401

        if args.offline:
            ok("Playwright installed (browser copilot + PDF resumes available)")
        else:
            from playwright.sync_api import sync_playwright

            from offerhound import browser as browsers

            with sync_playwright() as p:
                b, channel = browsers.launch(p, cfg.apply.browser_channel, headless=True)
                b.close()
            ok(f"browser ready: {browsers.describe(channel)} (form pre-fill + PDF resumes)")
    except ImportError:
        warn(
            'form pre-fill + PDF resumes are off: pip install "offerhound[apply]" '
            "(uses your Chrome/Edge, no extra download)"
        )
    except Exception as e:
        warn(
            f"Playwright installed but no browser launched: {str(e).splitlines()[0]}. "
            "Install Chrome or run: playwright install chromium"
        )

    db = DB(ctx.paths.db)
    unresolved = []
    for c in cfg.companies:
        if c.ats == "auto":
            cached = db.cached_company(c.name)
            if cached is not None and not cached[0]:
                unresolved.append(c.name)
    if unresolved:
        warn(
            f"not found on any supported ATS (will be skipped): {', '.join(unresolved)}. "
            'Try `offerhound discover "Name" --slug their-slug`.'
        )
    if not args.offline:
        from offerhound import http

        try:
            http.get_json("https://boards-api.greenhouse.io/v1/boards/kraftonindia/jobs", retries=1)
            ok("internet + job APIs reachable")
        except http.HttpError as e:
            warn(f"couldn't reach the Greenhouse API ({e}). Behind a proxy/VPN? Set HTTPS_PROXY.")

    if os.environ.get(cfg.notify.discord_webhook_env) or os.environ.get(cfg.notify.telegram_bot_token_env):
        ok("notifications configured")
    else:
        warn("no notifications set up (optional): add a Discord webhook or Telegram bot to .env")

    print()
    print(f"  {'All good. Go hunt.' if not problems else f'{problems} problem(s) to fix above.'}\n")
    return 1 if problems else 0


def cmd_discover(ctx: Ctx, args: argparse.Namespace) -> int:
    from offerhound.discover import discover

    h = ctx.hunter()
    for name in args.names:
        print(f"\n  {name}")
        hits = discover(name, args.slug or None)
        if not hits:
            warn(
                "no board found on Greenhouse / Lever / Ashby / Workable / SmartRecruiters. "
                "Find their careers page URL and pass the slug with --slug."
            )
            h.db.cache_company(name, "", "")
            continue
        for hit in hits[:5]:
            print(f"     {hit.ats:<16} {hit.slug:<28} {hit.jobs} open jobs")
        best = hits[0]
        h.db.cache_company(name, best.ats, best.slug)
        ok(f"using {best.ats}:{best.slug}. To pin it, add to offerhound.toml:")
        print(
            f'\n     [[companies]]\n     name = "{name}"\n     ats = "{best.ats}"\n     slug = "{best.slug}"\n'
        )
    return 0


def _print_report(rep) -> None:  # noqa: ANN001
    if rep.fetched:
        total = sum(rep.fetched.values())
        ok(f"fetched {total} postings from {len(rep.fetched)} source(s), {rep.new} new, {rep.closed} closed")
    if rep.unresolved:
        warn(
            f"not on a supported job board (skipped): {', '.join(rep.unresolved)[:300]}. "
            'Find them with `offerhound discover "Name" --slug their-careers-slug`.'
        )
    if rep.skipped_sources:
        print(
            f"       skipped (fetched recently, use --force): {', '.join(sorted(set(rep.skipped_sources)))[:200]}"
        )
    if rep.scored or rep.filtered:
        ok(
            f"scored {rep.scored}, filtered out {rep.filtered}"
            + (f", AI-reviewed {rep.llm_scored}" if rep.llm_scored else "")
        )
    for e in rep.errors[:12]:
        warn(e)
    if rep.matched:
        print(f"\n  {_c('1', 'Top new matches')}")
        for j in rep.matched[:10]:
            print(f"   {score_badge(j.get('score'))} {j['id'][:7]}  {j['title'][:55]}  @ {j['company'][:28]}")
        print("\n  Review them: offerhound dashboard")


def cmd_fetch(ctx: Ctx, args: argparse.Namespace) -> int:
    rep = ctx.hunter().fetch(force=args.force)
    _print_report(rep)
    return 0


def cmd_score(ctx: Ctx, args: argparse.Namespace) -> int:
    rep = ctx.hunter().score(rescore=args.rescore)
    _print_report(rep)
    return 0


def cmd_run(ctx: Ctx, args: argparse.Namespace) -> int:
    h = ctx.hunter()
    print(f"\n  hunting... ({datetime.now().strftime('%d %b %H:%M')})")
    rep = h.run(force=args.force, send_notifications=not args.no_notify)
    h.db.set_meta("last_run", now_iso())
    _print_report(rep)
    follow = h.db.follow_ups(h.cfg.apply.follow_up_days)
    if follow:
        print(f"\n  {_c('1', 'Follow up?')} applied {h.cfg.apply.follow_up_days}+ days ago, no update:")
        for j in follow[:8]:
            print(
                f"     {j['id'][:7]}  {j['title'][:50]} @ {j['company'][:25]}  (applied {j['applied_at'][:10]})"
            )
    return 0


def cmd_list(ctx: Ctx, args: argparse.Namespace) -> int:
    h = ctx.hunter()
    statuses = None if args.all else (args.status or ["matched", "shortlisted", "tailored"])
    rows = h.db.jobs(statuses=statuses, min_score=args.min, query=args.query, limit=args.limit)
    if not rows:
        print("  nothing here yet. Try: offerhound run")
        return 0
    for j in rows:
        flag = " !" if j["red_flags"] else "  "
        print(
            f" {score_badge(j['score'])}{j['id'][:7]} {j['status'][:11]:<11}{flag} {j['title'][:48]:<48} "
            f"{j['company'][:22]:<22} {j['location'][:26]}"
        )
    print(f"\n  {len(rows)} job(s). Details: offerhound show <id>")
    return 0


def cmd_show(ctx: Ctx, args: argparse.Namespace) -> int:
    h = ctx.hunter()
    j = _find_job(h, args.id)
    print(f"\n  {_c('1', j['title'])}  @ {j['company']}")
    print(
        f"  {j['location'] or 'location n/a'}  |  {j['status']}  |  score {j['score']}"
        f" (keywords {j['keyword_score']}, AI {j['llm_score'] if j['llm_score'] is not None else 'n/a'})"
    )
    print(f"  {j['url']}")
    if j["attribution"]:
        print(f"  {j['attribution']}")
    for r in j["score_reasons"]:
        print(f"   + {r}")
    for r in j["red_flags"]:
        print(f"   ! {r}")
    if j["filtered_reason"]:
        print(f"   x filtered: {j['filtered_reason']}")
    if args.full:
        print("\n" + textwrap.indent(j["description"], "    "))
    for e in h.db.events(j["id"])[-8:]:
        print(f"   {e['at'][:16]}  {e['kind']}: {e['detail']}")
    print()
    return 0


def cmd_add(ctx: Ctx, args: argparse.Namespace) -> int:
    h = ctx.hunter()
    if args.text:
        desc = Path(args.text).read_text(encoding="utf-8") if args.text != "-" else sys.stdin.read()
        if not args.title or not args.company:
            raise SystemExit("--title and --company are required with --text")
        job = sources.manual_job(args.title, args.company, desc, args.url or "", args.location or "")
    elif args.url:
        job = sources.import_url(args.url)
    else:
        raise SystemExit("Give a URL, or --text FILE with --title and --company")
    job_id = h.add_job(job)
    row = h.db.get(job_id)
    ok(f"added {row['title']} @ {row['company']}  (id {job_id[:7]}, score {row['score']})")
    return 0


def cmd_tailor(ctx: Ctx, args: argparse.Namespace) -> int:
    h = ctx.hunter()
    j = _find_job(h, args.id)
    res = h.tailor_job(j["id"], with_cover=args.cover)
    ok(f"resume: {res.get('resume_pdf') or res['resume_html']}")
    if res.get("cover_letter"):
        ok(f"cover letter: {res['cover_letter']}")
    if res.get("answers"):
        ok(f"{res['questions']} application questions drafted: {res['answers']} (review in the dashboard)")
    for w in res["warnings"]:
        warn(w)
    if not res["used_llm"]:
        print("       (no AI configured: bullets were reordered by relevance, wording unchanged)")
    return 0


def run_copilot(h, job_id: str, log=print, interactive: bool = False) -> dict[str, Any]:  # noqa: ANN001
    from offerhound.apply import copilot_apply

    job = h.db.get(job_id)
    arts = h.db.artifacts(job_id)
    if "resume_html" not in arts:
        log("No tailored resume yet: generating one first...")
        h.tailor_job(job_id)
        arts = h.db.artifacts(job_id)
    resume = (arts.get("resume_pdf") or {}).get("path")
    if not resume:
        log("No PDF resume (Playwright missing?). You'll need to upload your resume yourself.")
    url = job["apply_url"] or job["url"]
    if not url:
        raise RuntimeError("This job has no application link.")
    res = copilot_apply(
        url,
        h.profile,
        resume_path=resume,
        cover_letter_path=(arts.get("cover_letter") or {}).get("path"),
        answers_path=(arts.get("answers") or {}).get("path"),
        browser_profile=h.paths.browser_profile,
        browser_channel=h.cfg.apply.browser_channel,
        log=log,
    )
    h.db.event(
        job_id, "copilot", f"pre-filled {res['filled']} field(s); {len(res['needs_you'])} left for you"
    )
    if res["submitted"]:
        h.db.set_status(job_id, "applied", "confirmation page detected")
    elif interactive:
        answer = input("\n  Did you submit the application? [y/N] ").strip().lower()
        if answer.startswith("y"):
            h.db.set_status(job_id, "applied", "confirmed by you")
            res["submitted"] = True
    return res


def cmd_apply(ctx: Ctx, args: argparse.Namespace) -> int:
    h = ctx.hunter()
    if args.browser:
        h.cfg.apply.browser_channel = args.browser
    j = _find_job(h, args.id)
    print(f"\n  Opening the application for {j['title']} @ {j['company']}...")
    try:
        res = run_copilot(h, j["id"], interactive=sys.stdin.isatty())
    except RuntimeError as e:
        bad(str(e))
        return 1
    if res["submitted"]:
        ok("marked as applied. Good luck!")
    return 0


def cmd_status(ctx: Ctx, args: argparse.Namespace) -> int:
    h = ctx.hunter()
    j = _find_job(h, args.id)
    h.db.set_status(j["id"], args.status, args.note or "")
    ok(f"{j['title']} @ {j['company']} -> {args.status}")
    return 0


def cmd_note(ctx: Ctx, args: argparse.Namespace) -> int:
    h = ctx.hunter()
    j = _find_job(h, args.id)
    h.db.add_note(j["id"], " ".join(args.text))
    ok("note saved")
    return 0


def cmd_dashboard(ctx: Ctx, args: argparse.Namespace) -> int:
    from offerhound.dashboard.server import serve

    serve(ctx.hunter(), port=args.port, open_browser=not args.no_open)
    return 0


def cmd_export(ctx: Ctx, args: argparse.Namespace) -> int:
    h = ctx.hunter()
    rows = h.db.jobs(
        statuses=None
        if args.all
        else ["shortlisted", "tailored", "applied", "interviewing", "offer", "rejected", "ghosted"],
        limit=100_000,
        order="updated",
    )
    out = Path(args.out)
    cols = [
        "id",
        "status",
        "score",
        "title",
        "company",
        "location",
        "url",
        "applied_at",
        "status_changed",
        "notes",
    ]
    with out.open("w", newline="", encoding="utf-8-sig") as f:  # -sig so Excel reads Unicode correctly
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    ok(f"wrote {len(rows)} rows to {out.resolve()}")
    return 0


def cmd_schedule(ctx: Ctx, args: argparse.Namespace) -> int:
    exe = sys.executable
    home = ctx.paths.home
    if os.name == "nt":
        cmd = f'"{exe}" -m offerhound --home "{home}" run'
        escaped = cmd.replace('"', '\\"')  # schtasks wants inner quotes escaped
        print(
            textwrap.dedent(f"""
          Run this once in Command Prompt to hunt every day at 09:15:

            schtasks /Create /SC DAILY /ST 09:15 /TN offerhound /TR "{escaped}" /F

          Remove it later with:  schtasks /Delete /TN offerhound /F
        """)
        )
    else:
        line = f'15 9 * * * "{exe}" -m offerhound --home "{home}" run >> "{home}/hunt.log" 2>&1'
        print(
            textwrap.dedent(f"""
          Add this line with `crontab -e` to hunt every day at 09:15:

            {line}
        """)
        )
    return 0


# --------------------------------------------------------------------------- #
# Parser
# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="offerhound",
        description="Local-first job hunting copilot. Finds roles, scores them, tailors your resume "
        "(without inventing anything), pre-fills applications, tracks everything.",
    )
    p.add_argument("--home", help="data folder (default: ~/offerhound or $OFFERHOUND_HOME)")
    p.add_argument("--version", action="version", version=f"offerhound {__version__}")
    sub = p.add_subparsers(dest="cmd", metavar="command")

    def add(name: str, fn, help_: str) -> argparse.ArgumentParser:  # noqa: ANN001
        sp = sub.add_parser(name, help=help_, description=help_)
        sp.set_defaults(fn=fn)
        return sp

    s = add("init", cmd_init, "set up your hunt (asks a few questions; flags skip them)")
    s.add_argument("--force", action="store_true", help="replace an existing config")
    s.add_argument("--roles", help=f"comma-separated: {', '.join(presets.ROLES)}")
    s.add_argument("--level", choices=list(presets.LEVELS))
    s.add_argument("--region", choices=list(presets.REGIONS))
    s.add_argument("--cities", help='on-site/hybrid cities, e.g. "Berlin, Munich"')
    s.add_argument("--industry", choices=["none", *presets.INDUSTRIES])
    s.add_argument("--no-remote", action="store_true", help="on-site/hybrid roles only")
    s.add_argument("--no-hybrid", action="store_true")
    s.add_argument("--resume", help="build your profile from this resume (PDF, DOCX, TXT, MD, JSON Resume)")
    s.add_argument("--yes", "-y", action="store_true", help="no questions, use defaults + flags")
    s = add("import-resume", cmd_import_resume, "build profile.toml from your existing resume")
    s.add_argument("file", help="PDF, DOCX, TXT, MD or JSON Resume file")
    s.add_argument("--no-ai", action="store_true", help="use the rule-based parser even if AI is set up")
    s = add("edit", cmd_edit, "open your profile, config or .env in an editor")
    s.add_argument("what", nargs="?", default="profile", choices=["profile", "config", "env"])
    s = add("doctor", cmd_doctor, "check that everything is set up correctly")
    s.add_argument("--offline", action="store_true", help="skip network checks")
    s = add("discover", cmd_discover, "find which ATS a company uses")
    s.add_argument("names", nargs="+", help='company names, e.g. "KRAFTON India"')
    s.add_argument("--slug", action="append", help="extra slug(s) to try")
    s = add("run", cmd_run, "fetch + score + notify (run this daily)")
    s.add_argument("--force", action="store_true", help="ignore refresh intervals")
    s.add_argument("--no-notify", action="store_true")
    s = add("fetch", cmd_fetch, "only fetch new postings")
    s.add_argument("--force", action="store_true")
    s = add("score", cmd_score, "only filter + score")
    s.add_argument("--rescore", action="store_true", help="re-score everything (after editing your config)")
    s = add("list", cmd_list, "list matches")
    s.add_argument("--status", action="append", choices=STATUSES)
    s.add_argument("--all", action="store_true", help="every status")
    s.add_argument("--min", type=int, help="minimum score")
    s.add_argument("--query", "-q", help="search title/company/location")
    s.add_argument("--limit", type=int, default=40)
    s = add("show", cmd_show, "show one job")
    s.add_argument("id")
    s.add_argument("--full", action="store_true", help="print the full description")
    s = add("add", cmd_add, "add a job you found yourself (URL or pasted text)")
    s.add_argument("url", nargs="?")
    s.add_argument("--text", help="file with the job description ('-' = stdin)")
    s.add_argument("--title")
    s.add_argument("--company")
    s.add_argument("--location")
    s = add("tailor", cmd_tailor, "generate a tailored resume (+ answers, cover letter)")
    s.add_argument("id")
    s.add_argument("--cover", action="store_true", help="also write a cover letter (needs AI)")
    s = add("apply", cmd_apply, "open the application and pre-fill it (you submit)")
    s.add_argument("id")
    s.add_argument("--browser", choices=["chrome", "msedge", "chromium"], help="use an installed browser")
    s = add("status", cmd_status, "update a job's status")
    s.add_argument("id")
    s.add_argument("status", choices=STATUSES)
    s.add_argument("--note")
    s = add("note", cmd_note, "add a note to a job")
    s.add_argument("id")
    s.add_argument("text", nargs="+")
    s = add("dashboard", cmd_dashboard, "open the local web dashboard")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-open", action="store_true", help="don't open a browser tab")
    s = add("export", cmd_export, "export your applications to CSV")
    s.add_argument("--out", default="offerhound-export.csv")
    s.add_argument("--all", action="store_true")
    add("schedule", cmd_schedule, "print the command to run offerhound daily")
    return p


def main(argv: list[str] | None = None) -> int:
    _setup_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "fn", None):
        if not resolve_home(args.home).config.exists():
            print(
                f"\n  {_c('1', 'offerhound')} {__version__}: finds the jobs, tailors the resume, never makes stuff up."
            )
            print(f"\n  New here? Start with:  {_c('1', 'offerhound init')}\n")
        parser.print_help()
        return 0
    ctx = Ctx(args.home)
    try:
        return int(args.fn(ctx, args) or 0)
    except ConfigError as e:
        bad(str(e))
        return 2
    except KeyboardInterrupt:
        print("\n  stopped.")
        return 130
    except (ValueError, RuntimeError) as e:
        bad(str(e))
        return 1
