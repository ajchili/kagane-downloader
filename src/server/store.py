"""
SQLite-backed job store for the download server.

A job is one series to download. Status moves queued -> running -> one of
done / partial / failed. Jobs left "running" by a crash or shutdown are put
back to "queued" when the store is opened.
"""

import json
import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

ACTIVE = ("queued", "running")
FINISHED = ("done", "partial", "failed")
STATUSES = ACTIVE + FINISHED

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id              TEXT PRIMARY KEY,
    series_id       TEXT NOT NULL,
    url             TEXT NOT NULL,
    title           TEXT,
    status          TEXT NOT NULL,
    reason          TEXT,
    message         TEXT NOT NULL DEFAULT '',
    total_chapters  INTEGER NOT NULL DEFAULT 0,
    already_downloaded INTEGER NOT NULL DEFAULT 0,
    to_download     INTEGER NOT NULL DEFAULT 0,
    ok              INTEGER NOT NULL DEFAULT 0,
    failed          INTEGER NOT NULL DEFAULT 0,
    skipped         INTEGER NOT NULL DEFAULT 0,
    chapters        TEXT NOT NULL DEFAULT '[]',
    report_path     TEXT,
    created_at      TEXT NOT NULL,
    started_at      TEXT,
    finished_at     TEXT
);
CREATE INDEX IF NOT EXISTS jobs_series_status ON jobs (series_id, status);
"""

_UPDATABLE = {"title", "status", "reason", "message", "total_chapters",
              "already_downloaded", "to_download", "ok", "failed", "skipped",
              "report_path", "started_at", "finished_at"}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class JobStore:
    def __init__(self, path: Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)
            self._db.execute(
                "UPDATE jobs SET status = 'queued', started_at = NULL, "
                "message = 'requeued after server restart' WHERE status = 'running'")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @staticmethod
    def _to_dict(row: Optional[sqlite3.Row]) -> Optional[dict]:
        if row is None:
            return None
        job = dict(row)
        job["chapters"] = json.loads(job["chapters"])
        return job

    def create_or_get(self, series_id: str, url: str) -> tuple[dict, bool]:
        """Queue a series, or return its existing queued/running job.

        Returns (job, created).
        """
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT * FROM jobs WHERE series_id = ? AND status IN ('queued', 'running') "
                "ORDER BY created_at LIMIT 1", (series_id,)).fetchone()
            if row:
                return self._to_dict(row), False
            job_id = uuid.uuid4().hex[:12]
            self._db.execute(
                "INSERT INTO jobs (id, series_id, url, status, created_at) "
                "VALUES (?, ?, ?, 'queued', ?)", (job_id, series_id, url, _now()))
            row = self._db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._to_dict(row), True

    def get(self, job_id: str) -> Optional[dict]:
        with self._lock:
            row = self._db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._to_dict(row)

    def list(self, status: Optional[str] = None, limit: int = 50) -> list[dict]:
        query, args = "SELECT * FROM jobs", []
        if status:
            query += " WHERE status = ?"
            args.append(status)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            return [self._to_dict(r) for r in self._db.execute(query, args)]

    def claim_next(self) -> Optional[dict]:
        """Mark the oldest queued job as running and return it."""
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT id FROM jobs WHERE status = 'queued' "
                "ORDER BY created_at, rowid LIMIT 1").fetchone()
            if not row:
                return None
            self._db.execute(
                "UPDATE jobs SET status = 'running', started_at = ?, finished_at = NULL, "
                "reason = NULL, message = '', ok = 0, failed = 0, skipped = 0, "
                "chapters = '[]', report_path = NULL WHERE id = ?", (_now(), row["id"]))
            got = self._db.execute("SELECT * FROM jobs WHERE id = ?", (row["id"],)).fetchone()
            return self._to_dict(got)

    def update(self, job_id: str, **fields) -> None:
        unknown = set(fields) - _UPDATABLE
        if unknown:
            raise ValueError(f"cannot update {sorted(unknown)}")
        if not fields:
            return
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self._lock, self._db:
            self._db.execute(f"UPDATE jobs SET {sets} WHERE id = ?", (*fields.values(), job_id))

    def add_chapter_result(self, job_id: str, result: dict) -> None:
        """Append one chapter result and bump the matching counter."""
        counter = {"ok": "ok", "failed": "failed", "skipped": "skipped"}[result["status"]]
        with self._lock, self._db:
            row = self._db.execute("SELECT chapters FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                return
            chapters = json.loads(row["chapters"])
            chapters.append(result)
            self._db.execute(
                f"UPDATE jobs SET chapters = ?, {counter} = {counter} + 1 WHERE id = ?",
                (json.dumps(chapters, ensure_ascii=False), job_id))
