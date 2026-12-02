"""Command-line interface. `offerhound --help` for everything."""

from __future__ import annotations

import argparse
import csv
import os
import sys
import textwrap
from datetime import datetime
from importlib import resources
from pathlib import Path
from typing import Any

from offerhound import __version__, sources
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


def cmd_init(ctx: Ctx, args: argparse.Namespace) -> int:
    home = ctx.paths.home
    home.mkdir(parents=True, exist_ok=True)
    pkg = resources.files("offerhound") / "examples"
    created = []
    for src_name, dest in (
        ("config.example.toml", ctx.paths.config),
        ("profile.example.toml", ctx.paths.profile),
        ("env.example", ctx.paths.env),
    ):
        if dest.exists() and not args.force:
            warn(f"{dest.name} already exists, kept it (use --force to overwrite)")
            continue
        dest.write_text((pkg / src_name).read_text(encoding="utf-8"), encoding="utf-8")
        created.append(dest.name)
    (home / ".gitignore").write_text("*\n", encoding="utf-8")  # this folder is private: never commit it
    DB(ctx.paths.db).close()
    for name in created:
        ok(f"created {home / name}")
    print(
        textwrap.dedent(f"""
      Next:
        1. Fill in {ctx.paths.profile}  (your real facts: the AI can only use what's here)
        2. Tune {ctx.paths.config}  (roles, locations, companies)
        3. Optional: put an API key in {ctx.paths.env} for AI scoring/tailoring
        4. offerhound doctor     # checks everything
        5. offerhound run        # first hunt
        6. offerhound dashboard  # review matches in your browser
    """)
    )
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

            with sync_playwright() as p:
                b = p.chromium.launch(channel=cfg.apply.browser_channel or None, headless=True)
                b.close()
            ok("Playwright browser launches (copilot + PDF resumes ready)")
    except ImportError:
        warn(
            'browser copilot/PDF not installed: pip install "offerhound[apply]" && playwright install chromium'
        )
    except Exception as e:
        warn(
            f"Playwright installed but the browser didn't launch: {str(e).splitlines()[0]}. "
            'Run: playwright install chromium   (or set apply.browser_channel = "chrome")'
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

    s = add("init", cmd_init, "create your config + profile templates")
    s.add_argument("--force", action="store_true", help="overwrite existing files")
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
