"""The Hunter: fetch -> filter -> score -> notify -> tailor. Used by CLI and dashboard."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from offerhound import filters, http, notify, scoring
from offerhound.config import Company, Config, Paths, Profile
from offerhound.db import DB, row_to_job
from offerhound.discover import discover
from offerhound.llm import LLM, LLMError
from offerhound.models import Job
from offerhound.render import html_to_pdf, resume_html, safe_filename
from offerhound.sources import ATS, boards
from offerhound.tailor import cover_letter, draft_answers, tailor
from offerhound.text import fold, matches

# How often each source may be polled (politeness + their API terms).
REFRESH = {
    "ats": timedelta(hours=2),
    "himalayas": timedelta(hours=3),
    "remoteok": timedelta(hours=3),
    "remotive": timedelta(hours=8),  # their jobs are delayed 24h anyway; they ask for low frequency
}
RESCORABLE = ("new", "matched", "filtered")


@dataclass
class Report:
    fetched: dict[str, int] = field(default_factory=dict)
    new: int = 0
    closed: int = 0
    errors: list[str] = field(default_factory=list)
    scored: int = 0
    matched: list[dict[str, Any]] = field(default_factory=list)
    filtered: int = 0
    llm_scored: int = 0
    skipped_sources: list[str] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.__dict__,
            "matched": [
                {"id": j["id"], "title": j["title"], "company": j["company"], "score": j.get("score")}
                for j in self.matched
            ],
        }


class Hunter:
    def __init__(
        self, paths: Paths, cfg: Config, profile: Profile, db: DB, log: Callable[[str], None] = print
    ) -> None:
        self.paths, self.cfg, self.profile, self.db = paths, cfg, profile, db
        self.llm = LLM(cfg.llm)
        self.log = log
        self._lock = threading.Lock()
        self._unresolved: list[str] = []

    # ------------------------------------------------------------ companies
    def resolve_company(self, c: Company) -> tuple[str, str] | None:
        if c.ats != "auto":
            return c.ats, c.slug
        cached = self.db.cached_company(c.name)
        if cached:
            return cached if cached[0] else None
        self.log(f"  discovering where {c.name} posts jobs...")
        hits = discover(c.name, [c.slug] if c.slug else None)
        if hits:
            self.db.cache_company(c.name, hits[0].ats, hits[0].slug)
            self.log(f"  found {c.name} on {hits[0].ats} ({hits[0].slug}, {hits[0].jobs} open jobs)")
            return hits[0].ats, hits[0].slug
        self.db.cache_company(c.name, "", "")  # remember the miss; `offerhound discover` retries
        self._unresolved.append(c.name)
        return None

    # ---------------------------------------------------------------- fetch
    def fetch(self, force: bool = False) -> Report:
        rep = Report()
        self._unresolved = []
        companies = [c for c in self.cfg.companies if c.enabled]

        def fetch_company(c: Company) -> tuple[str, list[Job] | None, str | None, str]:
            resolved = self.resolve_company(c)
            if not resolved:
                return c.name, None, None, ""
            ats, slug = resolved
            key = f"{ats}:{slug}"
            if not force and not self.db.due(key, REFRESH["ats"]):
                return c.name, None, None, key
            try:
                return c.name, ATS[ats].fetch(slug, c.name), None, key
            except http.HttpError as e:
                return c.name, None, f"{c.name} ({ats}): {e}", key

        for done, (name, jobs, err, key) in enumerate(http.each(fetch_company, companies), 1):
            if err:
                rep.errors.append(err)
            elif jobs is None:
                if key:
                    rep.skipped_sources.append(name)
            else:
                ats, slug = key.split(":", 1)
                st = self.db.upsert_jobs(jobs, board_key=slug)
                self.db.mark_fetched(key)
                rep.fetched[name] = len(jobs)
                rep.new += st["new"]
                rep.closed += st["closed"]
            if http.IN_BROWSER and (done % 10 == 0 or done == len(companies)):
                # one board at a time in the browser, so say how far along it is
                self.log(f"  {done} of {len(companies)} company boards read")

        b = self.cfg.boards
        board_jobs: list[tuple[str, Callable[[], list[Job]]]] = []
        if b.himalayas.enabled and http.IN_BROWSER:
            self.log("  skipped Himalayas: it doesn't let web pages read its API (the installed app can)")
        elif b.himalayas.enabled:
            board_jobs.append(
                (
                    "himalayas",
                    lambda: boards.fetch_himalayas(
                        b.himalayas.queries, b.himalayas.country, b.himalayas.max_pages
                    ),
                )
            )
        if b.remoteok.enabled:
            board_jobs.append(("remoteok", lambda: boards.fetch_remoteok(b.remoteok.tags)))
        if b.remotive.enabled:
            board_jobs.append(("remotive", lambda: boards.fetch_remotive(b.remotive.categories)))
        for name, fn in board_jobs:
            if not force and not self.db.due(name, REFRESH[name]):
                rep.skipped_sources.append(name)
                continue
            try:
                jobs = fn()
            except http.HttpError as e:
                rep.errors.append(f"{name}: {e}")
                continue
            st = self.db.upsert_jobs(jobs)
            self.db.mark_fetched(name)
            rep.fetched[name] = len(jobs)
            rep.new += st["new"]
        rep.unresolved = sorted(self._unresolved)
        return rep

    # ---------------------------------------------------------------- score
    def _quick_title_ok(self, title: str) -> bool:
        t = fold(title)
        return any(matches(t, tr.title_keywords) for tr in self.cfg.tracks) or bool(
            matches(t, self.cfg.search.level_keywords)
        )

    def score(
        self,
        rescore: bool = False,
        rep: Report | None = None,
        only_ids: list[str] | None = None,
        trusted: set[str] | None = None,
    ) -> Report:
        """Filter + score jobs. ``trusted`` ids (jobs you added yourself) skip the filters."""
        rep = rep or Report()
        trusted = trusted or set()
        statuses = RESCORABLE if (rescore or only_ids) else ("new",)
        rows = [
            r for r in self.db.jobs(statuses=statuses, limit=100_000, order="recent") if not r["duplicate_of"]
        ]
        if only_ids is not None:
            rows = [r for r in rows if r["id"] in set(only_ids)]
        passed: list[tuple[dict[str, Any], scoring.Score, list[str]]] = []

        for row in rows:
            if row["needs_detail"]:
                if not self._quick_title_ok(row["title"]):
                    self._filter(row, "title doesn't match any of your tracks")
                    rep.filtered += 1
                    continue
                try:
                    job = ATS[row["source"]].hydrate(row_to_job(row))
                    self.db.update(
                        row["id"], description=job.description, needs_detail=0, apply_url=job.apply_url
                    )
                    row["description"] = job.description
                except (http.HttpError, AttributeError, KeyError) as e:
                    rep.errors.append(f"details for {row['title']} @ {row['company']}: {e}")
                    continue

            is_trusted = row["source"] == "manual" or row["id"] in trusted
            if not is_trusted:  # you added it yourself: never auto-reject
                res = filters.check(row, self.cfg)
                if not res.passed:
                    self._filter(row, res.reason)
                    rep.filtered += 1
                    continue
                flags = res.flags
            else:
                flags = []
            passed.append((row, scoring.keyword_score(row, self.cfg, self.profile), flags))

        # LLM pass on the most promising jobs only (cost control).
        llm_results: dict[str, tuple[int, list[str], list[str]]] = {}
        if self.llm.enabled:
            fp = scoring.profile_fingerprint(self.profile)
            candidates = sorted(
                [
                    p
                    for p in passed
                    if p[1].score >= self.cfg.llm.min_keyword_score_for_llm
                    or p[0]["source"] == "manual"
                    or p[0]["id"] in trusted
                ],
                key=lambda p: -p[1].score,
            )
            # the shared AI is a small allowance per person: keep it for fit checks and tailoring
            budget = 0 if self.llm.is_shared else self.cfg.llm.max_scores_per_run
            for row, _kw, _flags in candidates:
                if row["llm_score"] is not None and self.db.get_meta(f"llmfp:{row['id']}") == fp:
                    llm_results[row["id"]] = (row["llm_score"], [], list(row["red_flags"]))
                    continue
                if budget <= 0:
                    break
                try:
                    llm_results[row["id"]] = scoring.llm_score(row, self.profile, self.llm)
                    self.db.set_meta(f"llmfp:{row['id']}", fp)
                    rep.llm_scored += 1
                    budget -= 1
                except (LLMError, ValueError) as e:
                    rep.errors.append(f"AI scoring stopped: {e}")
                    break

        for row, kw, flags in passed:
            llm = llm_results.get(row["id"])
            final = scoring.combine(kw.score, llm[0] if llm else None)
            reasons = list(kw.reasons) + ([f"AI: {w}" for w in llm[1]] if llm else [])
            red = list(dict.fromkeys(flags + (llm[2] if llm else [])))
            fields: dict[str, Any] = dict(
                keyword_score=kw.score,
                score=final,
                score_reasons=reasons,
                red_flags=red,
                track=kw.track,
                filtered_reason="",
            )
            if llm:
                fields["llm_score"] = llm[0]
            self.db.update(row["id"], **fields)
            rep.scored += 1
            if final < self.cfg.scoring.min_score and row["source"] != "manual" and row["id"] not in trusted:
                if row["status"] != "filtered":
                    self.db.set_status(row["id"], "filtered", f"score {final} < {self.cfg.scoring.min_score}")
                self.db.update(
                    row["id"],
                    filtered_reason=f"score {final} below your minimum {self.cfg.scoring.min_score}",
                )
                rep.filtered += 1
            else:
                if row["status"] != "matched":
                    self.db.set_status(row["id"], "matched", f"score {final}")
                rep.matched.append({**row, "score": final})
        rep.matched.sort(key=lambda j: -(j.get("score") or 0))
        return rep

    def add_job(self, job: Job) -> str:
        """A job you found yourself: store it and score it, never filter it out."""
        self.db.upsert_jobs([job])
        row = self.db.get(job.id)
        if row and row["duplicate_of"]:
            return row["duplicate_of"]
        if row and row["status"] not in RESCORABLE:
            return job.id  # already in your pipeline; leave its status alone
        self.score(only_ids=[job.id], trusted={job.id})
        self.db.event(job.id, "added", "added by you")
        return job.id

    def _filter(self, row: dict[str, Any], reason: str) -> None:
        if row["status"] != "filtered":
            self.db.set_status(row["id"], "filtered", reason)
        self.db.update(row["id"], filtered_reason=reason)

    # ------------------------------------------------------------------ run
    def run(self, force: bool = False, send_notifications: bool = True) -> Report:
        with self._lock:
            rep = self.fetch(force=force)
            self.score(rep=rep)
            ghosted = self.db.auto_ghost(self.cfg.apply.ghost_after_days)
            if ghosted:
                self.log(
                    f"  marked {ghosted} application(s) as ghosted (no reply in "
                    f"{self.cfg.apply.ghost_after_days} days)"
                )
            if send_notifications:
                strong = [
                    j
                    for j in self.db.jobs(statuses=["matched"], min_score=self.cfg.notify.min_score)
                    if not j["notified"]
                ]
                errs = notify.send(self.cfg.notify, strong)
                rep.errors += errs
                if not errs:
                    for j in strong:
                        self.db.update(j["id"], notified=1)
            return rep

    # --------------------------------------------------------------- tailor
    def tailor_job(self, job_id: str, with_cover: bool = False) -> dict[str, Any]:
        job = self.db.get(job_id)
        if not job:
            raise KeyError(job_id)
        out_dir = self.paths.job_dir(job_id)
        out_dir.mkdir(parents=True, exist_ok=True)
        b = self.profile.basics
        base = safe_filename(b.first_name, b.last_name, "Resume", job["company"])

        t = tailor(self.profile, job, self.llm if self.llm.enabled else None)
        html_path = out_dir / f"{base}.html"
        html_path.write_text(
            resume_html(self.profile, t, f"{b.full_name} - {job['title']}"), encoding="utf-8"
        )
        self.db.save_artifact(
            job_id,
            "resume_html",
            path=str(html_path),
            content=json.dumps({"changes": t.changes, "used_llm": t.used_llm}),
            warnings=t.warnings,
        )
        result: dict[str, Any] = {
            "resume_html": str(html_path),
            "warnings": list(t.warnings),
            "used_llm": t.used_llm,
        }
        todos = self.profile.todo_fields()
        if todos:
            result["warnings"].insert(
                0,
                f"Your profile still has {len(todos)} TODO(s) ({', '.join(todos[:3])}); "
                "they were left off. Fill them in profile.toml.",
            )

        if self.cfg.apply.resume_pdf:
            pdf_path = out_dir / f"{base}.pdf"
            try:
                if html_to_pdf(html_path, pdf_path, self.cfg.apply.browser_channel):
                    self.db.save_artifact(job_id, "resume_pdf", path=str(pdf_path))
                    result["resume_pdf"] = str(pdf_path)
                else:
                    result["warnings"].append(
                        "PDF skipped: install the browser extra "
                        '(pip install "offerhound[apply]" && playwright install chromium). '
                        "You can also open the HTML and Print > Save as PDF."
                    )
            except Exception as e:  # PDF is a convenience; never fail tailoring over it
                result["warnings"].append(
                    f"PDF rendering failed ({e}); open the HTML and print to PDF instead"
                )

        if with_cover and self.llm.enabled:
            try:
                text, problems = cover_letter(self.profile, job, self.llm)
                path = out_dir / safe_filename(
                    b.first_name, b.last_name, "Cover_Letter", job["company"] + ".txt"
                )
                path.write_text(text, encoding="utf-8")
                self.db.save_artifact(job_id, "cover_letter", path=str(path), content=text, warnings=problems)
                result["cover_letter"] = str(path)
                result["warnings"] += [f"cover letter: {p}" for p in problems]
            except LLMError as e:
                result["warnings"].append(f"cover letter skipped: {e}")

        questions: list[dict[str, Any]] = []
        if job["source"] == "greenhouse":
            try:
                from offerhound.sources import greenhouse

                questions = greenhouse.questions(job["board"], job["source_id"])
            except http.HttpError as e:
                result["warnings"].append(f"couldn't load application questions: {e}")
        if questions:
            answers = draft_answers(questions, self.profile, job, self.llm if self.llm.enabled else None)
            path = out_dir / "answers.json"
            path.write_text(json.dumps(answers, indent=2, ensure_ascii=False), encoding="utf-8")
            self.db.save_artifact(job_id, "answers", path=str(path), content=json.dumps(answers))
            result["answers"] = str(path)
            result["questions"] = len(answers)

        if job["status"] in ("matched", "shortlisted", "new", "filtered"):
            self.db.set_status(job_id, "tailored", "resume generated")
        self.db.event(job_id, "tailored", "; ".join(result["warnings"])[:500])
        return result
