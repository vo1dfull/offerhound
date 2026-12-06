"""SQLite storage. One file, no server, survives crashes (WAL mode)."""

from __future__ import annotations

import json
import sqlite3
import sys
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from offerhound.models import COMPLETE_BOARD_SOURCES, SOURCE_PRIORITY, STATUSES, Job

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id              TEXT PRIMARY KEY,
    source          TEXT NOT NULL,
    source_id       TEXT NOT NULL,
    board           TEXT NOT NULL DEFAULT '',
    company         TEXT NOT NULL,
    title           TEXT NOT NULL,
    location        TEXT NOT NULL DEFAULT '',
    remote          INTEGER,
    url             TEXT NOT NULL DEFAULT '',
    apply_url       TEXT NOT NULL DEFAULT '',
    description     TEXT NOT NULL DEFAULT '',
    posted_at       TEXT,
    employment_type TEXT NOT NULL DEFAULT '',
    department      TEXT NOT NULL DEFAULT '',
    salary          TEXT NOT NULL DEFAULT '',
    attribution     TEXT NOT NULL DEFAULT '',
    needs_detail    INTEGER NOT NULL DEFAULT 0,
    extra           TEXT NOT NULL DEFAULT '{}',
    dedup_key       TEXT NOT NULL,
    duplicate_of    TEXT,
    status          TEXT NOT NULL DEFAULT 'new',
    keyword_score   INTEGER,
    llm_score       INTEGER,
    score           INTEGER,
    score_reasons   TEXT NOT NULL DEFAULT '[]',
    red_flags       TEXT NOT NULL DEFAULT '[]',
    filtered_reason TEXT NOT NULL DEFAULT '',
    track           TEXT NOT NULL DEFAULT '',
    notes           TEXT NOT NULL DEFAULT '',
    first_seen      TEXT NOT NULL,
    last_seen       TEXT NOT NULL,
    closed_at       TEXT,
    applied_at      TEXT,
    status_changed  TEXT NOT NULL,
    notified        INTEGER NOT NULL DEFAULT 0,
    UNIQUE (source, source_id)
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_dedup ON jobs(dedup_key);
CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(score);

CREATE TABLE IF NOT EXISTS events (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id  TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    at      TEXT NOT NULL,
    kind    TEXT NOT NULL,
    detail  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_events_job ON events(job_id);

CREATE TABLE IF NOT EXISTS artifacts (
    job_id     TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,
    path       TEXT NOT NULL DEFAULT '',
    content    TEXT NOT NULL DEFAULT '',
    warnings   TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    PRIMARY KEY (job_id, kind)
);

CREATE TABLE IF NOT EXISTS companies (
    name        TEXT PRIMARY KEY,
    ats         TEXT NOT NULL DEFAULT '',
    slug        TEXT NOT NULL DEFAULT '',
    resolved_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class DB:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        # WAL needs shared memory, which the browser version's file system doesn't have
        if self.path != ":memory:" and sys.platform != "emscripten":
            self.conn.execute("PRAGMA journal_mode = WAL")
        self._migrate()

    def _all(self, sql: str, args: tuple | list = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, args).fetchall()

    def _one(self, sql: str, args: tuple | list = ()) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute(sql, args).fetchone()

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def snapshot(self, dest: Path) -> None:
        """Write a consistent copy to ``dest``, even while the database is in use."""
        with self._lock:
            self.conn.commit()
            self.conn.execute("VACUUM INTO ?", (str(dest),))

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    def _migrate(self) -> None:
        with self.tx() as c:
            version = c.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise RuntimeError(
                    f"Database was created by a newer offerhound (schema {version}). Upgrade offerhound."
                )
            c.executescript(SCHEMA)
            c.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    # ------------------------------------------------------------------ meta
    def get_meta(self, key: str, default: str | None = None) -> str | None:
        row = self._one("SELECT value FROM meta WHERE key = ?", (key,))
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def due(self, key: str, every: timedelta) -> bool:
        last = self.get_meta(f"last_fetch:{key}")
        if not last:
            return True
        try:
            return datetime.now(UTC) - datetime.fromisoformat(last) >= every
        except ValueError:
            return True

    def mark_fetched(self, key: str) -> None:
        self.set_meta(f"last_fetch:{key}", now_iso())

    # ------------------------------------------------------------------ jobs
    def upsert_jobs(self, jobs: Iterable[Job], *, board_key: str | None = None) -> dict[str, int]:
        """Insert new jobs, refresh existing ones, detect duplicates and closures.

        If ``board_key`` is given and the jobs come from a complete-board source,
        any previously seen job of that board missing from ``jobs`` is closed.
        """
        stats = {"new": 0, "updated": 0, "duplicates": 0, "closed": 0, "reopened": 0}
        ts = now_iso()
        seen_ids: list[str] = []
        source_of_board = None
        with self.tx() as c:
            for job in jobs:
                seen_ids.append(job.id)
                source_of_board = job.source
                row = c.execute("SELECT id, closed_at, status FROM jobs WHERE id = ?", (job.id,)).fetchone()
                if row:
                    c.execute(
                        """UPDATE jobs SET title=?, location=?, remote=?, url=?, apply_url=?,
                           description=CASE WHEN ? != '' THEN ? ELSE description END,
                           posted_at=COALESCE(?, posted_at), employment_type=?, department=?, salary=?,
                           attribution=?, last_seen=?, closed_at=NULL,
                           status=CASE WHEN status='closed' THEN 'new' ELSE status END
                           WHERE id=?""",
                        (
                            job.title,
                            job.location,
                            _b(job.remote),
                            job.url,
                            job.apply_url,
                            job.description,
                            job.description,
                            job.posted_at,
                            job.employment_type,
                            job.department,
                            job.salary,
                            job.attribution,
                            ts,
                            job.id,
                        ),
                    )
                    stats["updated"] += 1
                    if row["closed_at"]:
                        stats["reopened"] += 1
                    continue

                dup_of = self._find_duplicate(c, job)
                status = "new"
                if dup_of:
                    stats["duplicates"] += 1
                    status = "filtered"
                c.execute(
                    """INSERT INTO jobs (id, source, source_id, board, company, title, location, remote, url,
                       apply_url, description, posted_at, employment_type, department, salary, attribution,
                       needs_detail, extra, dedup_key, duplicate_of, status, filtered_reason, first_seen,
                       last_seen, status_changed)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        job.id,
                        job.source,
                        job.source_id,
                        job.board,
                        job.company,
                        job.title,
                        job.location,
                        _b(job.remote),
                        job.url,
                        job.apply_url,
                        job.description,
                        job.posted_at,
                        job.employment_type,
                        job.department,
                        job.salary,
                        job.attribution,
                        int(job.needs_detail),
                        json.dumps(job.extra),
                        job.dedup_key,
                        dup_of,
                        status,
                        f"duplicate of {dup_of}" if dup_of else "",
                        ts,
                        ts,
                        ts,
                    ),
                )
                stats["new"] += 1

            if board_key and source_of_board in COMPLETE_BOARD_SOURCES:
                stats["closed"] = self._close_missing(c, source_of_board, board_key, seen_ids, ts)
        return stats

    def _find_duplicate(self, c: sqlite3.Connection, job: Job) -> str | None:
        rows = c.execute(
            "SELECT id, source FROM jobs WHERE dedup_key = ? AND duplicate_of IS NULL AND closed_at IS NULL",
            (job.dedup_key,),
        ).fetchall()
        if not rows:
            return None
        mine = SOURCE_PRIORITY.get(job.source, 0)
        best = max(rows, key=lambda r: SOURCE_PRIORITY.get(r["source"], 0))
        if SOURCE_PRIORITY.get(best["source"], 0) >= mine:
            return best["id"]
        # The new copy is better (e.g. ATS beats an aggregator): demote the old ones,
        # but only if you haven't acted on them yet.
        for r in rows:
            c.execute(
                """UPDATE jobs SET duplicate_of = ?, status = 'filtered', filtered_reason = ?
                   WHERE id = ? AND status IN ('new', 'matched', 'filtered')""",
                (job.id, f"duplicate of {job.id}", r["id"]),
            )
        return None

    def _close_missing(self, c: sqlite3.Connection, source: str, board: str, seen: list[str], ts: str) -> int:
        placeholders = ",".join("?" * len(seen)) or "''"
        rows = c.execute(
            f"""SELECT id, status FROM jobs WHERE source = ? AND board = ? AND closed_at IS NULL
                AND id NOT IN ({placeholders})""",  # noqa: S608 - placeholders only
            (source, board, *seen),
        ).fetchall()
        for r in rows:
            new_status = (
                "closed" if r["status"] in ("new", "matched", "shortlisted", "tailored") else r["status"]
            )
            c.execute(
                "UPDATE jobs SET closed_at = ?, status = ?, status_changed = ? WHERE id = ?",
                (ts, new_status, ts, r["id"]),
            )
            self._event(c, r["id"], "closed", "posting no longer listed on the company board")
        return len(rows)

    def get(self, job_id: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM jobs WHERE id = ?", (job_id,))
        return _row(row) if row else None

    def find(self, prefix: str) -> dict[str, Any] | None:
        """Look up by full id or unique prefix (handy on the CLI)."""
        rows = self._all("SELECT * FROM jobs WHERE id LIKE ? LIMIT 2", (prefix + "%",))
        return _row(rows[0]) if len(rows) == 1 else None

    def jobs(
        self,
        *,
        statuses: Iterable[str] | None = None,
        min_score: int | None = None,
        query: str | None = None,
        limit: int = 500,
        order: str = "score",
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM jobs WHERE 1=1"
        args: list[Any] = []
        if statuses:
            statuses = list(statuses)
            sql += f" AND status IN ({','.join('?' * len(statuses))})"
            args += statuses
        if min_score is not None:
            sql += " AND COALESCE(score, 0) >= ?"
            args.append(min_score)
        if query:
            sql += " AND (title LIKE ? OR company LIKE ? OR location LIKE ?)"
            q = f"%{query}%"
            args += [q, q, q]
        orders = {
            "score": "COALESCE(score, -1) DESC, first_seen DESC",
            "recent": "first_seen DESC",
            "updated": "status_changed DESC",
        }
        sql += f" ORDER BY {orders.get(order, orders['score'])} LIMIT ?"
        args.append(int(limit))
        return [_row(r) for r in self._all(sql, args)]

    def update(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        allowed = {
            "description",
            "needs_detail",
            "keyword_score",
            "llm_score",
            "score",
            "score_reasons",
            "red_flags",
            "filtered_reason",
            "track",
            "notes",
            "notified",
            "apply_url",
        }
        bad = set(fields) - allowed
        if bad:
            raise ValueError(f"cannot update {bad}")
        for k in ("score_reasons", "red_flags"):
            if k in fields and not isinstance(fields[k], str):
                fields[k] = json.dumps(fields[k])
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self.tx() as c:
            c.execute(f"UPDATE jobs SET {sets} WHERE id = ?", (*fields.values(), job_id))  # noqa: S608

    def set_status(self, job_id: str, status: str, note: str = "") -> None:
        if status not in STATUSES:
            raise ValueError(f"unknown status '{status}'. Use one of: {', '.join(STATUSES)}")
        ts = now_iso()
        with self.tx() as c:
            cur = c.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not cur:
                raise KeyError(job_id)
            extra = ", applied_at = COALESCE(applied_at, ?)" if status == "applied" else ""
            params: tuple[Any, ...] = (status, ts, ts, job_id) if extra else (status, ts, job_id)
            c.execute(f"UPDATE jobs SET status = ?, status_changed = ?{extra} WHERE id = ?", params)  # noqa: S608
            self._event(c, job_id, "status", f"{cur['status']} -> {status}" + (f": {note}" if note else ""))

    def add_note(self, job_id: str, note: str) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE jobs SET notes = TRIM(notes || char(10) || ?) WHERE id = ?",
                (f"[{now_iso()[:10]}] {note}", job_id),
            )
            self._event(c, job_id, "note", note)

    def event(self, job_id: str, kind: str, detail: str = "") -> None:
        with self.tx() as c:
            self._event(c, job_id, kind, detail)

    @staticmethod
    def _event(c: sqlite3.Connection, job_id: str, kind: str, detail: str) -> None:
        c.execute(
            "INSERT INTO events(job_id, at, kind, detail) VALUES (?,?,?,?)", (job_id, now_iso(), kind, detail)
        )

    def events(self, job_id: str) -> list[dict[str, Any]]:
        rows = self._all("SELECT at, kind, detail FROM events WHERE job_id = ? ORDER BY id", (job_id,))
        return [dict(r) for r in rows]

    # ------------------------------------------------------------- artifacts
    def save_artifact(
        self, job_id: str, kind: str, *, path: str = "", content: str = "", warnings: list[str] | None = None
    ) -> None:
        with self.tx() as c:
            c.execute(
                """INSERT INTO artifacts(job_id, kind, path, content, warnings, created_at) VALUES (?,?,?,?,?,?)
                   ON CONFLICT(job_id, kind) DO UPDATE SET path=excluded.path, content=excluded.content,
                   warnings=excluded.warnings, created_at=excluded.created_at""",
                (job_id, kind, path, content, json.dumps(warnings or []), now_iso()),
            )

    def artifacts(self, job_id: str) -> dict[str, dict[str, Any]]:
        rows = self._all("SELECT * FROM artifacts WHERE job_id = ?", (job_id,))
        out = {}
        for r in rows:
            d = dict(r)
            d["warnings"] = json.loads(d["warnings"] or "[]")
            out[d["kind"]] = d
        return out

    # ------------------------------------------------------------- companies
    def cached_company(self, name: str) -> tuple[str, str] | None:
        row = self._one("SELECT ats, slug FROM companies WHERE name = ?", (name,))
        return (row["ats"], row["slug"]) if row else None

    def cache_company(self, name: str, ats: str, slug: str) -> None:
        with self.tx() as c:
            c.execute(
                """INSERT INTO companies(name, ats, slug, resolved_at) VALUES (?,?,?,?)
                   ON CONFLICT(name) DO UPDATE SET ats=excluded.ats, slug=excluded.slug,
                   resolved_at=excluded.resolved_at""",
                (name, ats, slug, now_iso()),
            )

    # ----------------------------------------------------------------- stats
    def stats(self) -> dict[str, Any]:
        counts = {s: 0 for s in STATUSES}
        for r in self._all("SELECT status, COUNT(*) n FROM jobs GROUP BY status"):
            counts[r["status"]] = r["n"]
        applied = (
            counts["applied"]
            + counts["interviewing"]
            + counts["offer"]
            + counts["rejected"]
            + counts["ghosted"]
        )
        responded = counts["interviewing"] + counts["offer"] + counts["rejected"]
        weekly = [
            dict(r)
            for r in self._all(
                # week = the Monday it starts on, so the chart can say "Oct 20" instead of "43"
                """SELECT date(applied_at, 'weekday 0', '-6 days') AS week, COUNT(*) AS n FROM jobs
                   WHERE applied_at IS NOT NULL GROUP BY week ORDER BY week DESC LIMIT 12"""
            )
        ]
        return {
            "counts": counts,
            "total": sum(counts.values()),
            "applied_total": applied,
            "response_rate": round(100 * responded / applied) if applied else None,
            "interview_rate": round(100 * (counts["interviewing"] + counts["offer"]) / applied)
            if applied
            else None,
            "weekly_applied": _every_week(weekly),
        }

    def follow_ups(self, after_days: int) -> list[dict[str, Any]]:
        cutoff = (datetime.now(UTC) - timedelta(days=after_days)).isoformat()
        rows = self._all(
            "SELECT * FROM jobs WHERE status = 'applied' AND applied_at <= ? ORDER BY applied_at", (cutoff,)
        )
        return [_row(r) for r in rows]

    def auto_ghost(self, after_days: int) -> int:
        cutoff = (datetime.now(UTC) - timedelta(days=after_days)).isoformat()
        ids = [
            r["id"]
            for r in self._all(
                "SELECT id FROM jobs WHERE status = 'applied' AND status_changed <= ?", (cutoff,)
            )
        ]
        for job_id in ids:
            self.set_status(job_id, "ghosted", f"no update for {after_days} days")
        return len(ids)


def _every_week(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The last 12 weeks up to this one, from your first application on. Quiet weeks count as 0."""
    if not rows:
        return []
    n = {r["week"]: r["n"] for r in rows}
    today = datetime.now(UTC).date()
    monday = today - timedelta(days=today.weekday())
    weeks = [(monday - timedelta(weeks=i)).isoformat() for i in range(11, -1, -1)]
    return [{"week": w, "n": n.get(w, 0)} for w in weeks if w >= min(n)]


def _b(v: bool | None) -> int | None:
    return None if v is None else int(v)


def _row(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["remote"] = None if d.get("remote") is None else bool(d["remote"])
    for k in ("score_reasons", "red_flags"):
        try:
            d[k] = json.loads(d.get(k) or "[]")
        except json.JSONDecodeError:
            d[k] = []
    try:
        d["extra"] = json.loads(d.get("extra") or "{}")
    except json.JSONDecodeError:
        d["extra"] = {}
    return d


def row_to_job(d: dict[str, Any]) -> Job:
    return Job(
        source=d["source"],
        source_id=d["source_id"],
        company=d["company"],
        title=d["title"],
        location=d["location"],
        remote=d["remote"],
        url=d["url"],
        apply_url=d["apply_url"],
        description=d["description"],
        posted_at=d["posted_at"],
        employment_type=d["employment_type"],
        department=d["department"],
        salary=d["salary"],
        attribution=d["attribution"],
        board=d["board"],
        needs_detail=bool(d["needs_detail"]),
        extra=d.get("extra") or {},
    )
