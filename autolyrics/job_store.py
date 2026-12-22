"""SQLite-backed job registry for durable history across container restarts."""

from __future__ import annotations

import json
import shutil
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

from autolyrics.models import FileResult


@dataclass(slots=True)
class Job:
    """Processing job state shared by request handlers and worker threads."""

    job_id: str
    workspace: Path
    status: str = "queued"
    phase: str = "Waiting to start"
    total: int = 0
    processed: int = 0
    added: int = 0
    skipped: int = 0
    not_found: int = 0
    duplicates: int = 0
    errors: int = 0
    results: list[FileResult] = field(default_factory=list)
    error_message: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


class JobStore:
    """A thread-safe SQLite registry that survives process and container restarts."""

    _ACTIVE_STATUSES = {"queued", "running", "packaging"}
    _TERMINAL_STATUSES = {"completed", "failed"}

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._initialize()
        self._load_jobs()

    def add(self, job: Job) -> None:
        with self._lock, self._connection() as connection:
            self._jobs[job.job_id] = job
            self._save(connection, job)

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def update(self, job_id: str, **changes: Any) -> None:
        with self._lock, self._connection() as connection:
            job = self._jobs.get(job_id)
            if job is None:
                return
            for key, value in changes.items():
                if not hasattr(job, key):
                    raise AttributeError(f"Unknown job field: {key}")
                setattr(job, key, value)
            self._save(connection, job)

    def append_result(self, job_id: str, result: FileResult) -> None:
        with self._lock, self._connection() as connection:
            job = self._jobs.get(job_id)
            if job is None:
                return
            job.results.append(result)
            job.processed += 1
            if result.status in {"lyrics_added", "lyrics_added_synced"}:
                job.added += 1
            elif result.status in {"already_has_lyrics", "instrumental", "duplicate"}:
                job.skipped += 1
                if result.status == "duplicate":
                    job.duplicates += 1
            elif result.status in {"not_found", "low_confidence"}:
                job.not_found += 1
            elif result.status in {"error", "unsupported"}:
                job.errors += 1
            self._save(connection, job)

    def as_dict(self, job: Job) -> dict[str, Any]:
        with self._lock:
            payload = asdict(job)
            payload.pop("workspace", None)
            payload["results"] = [asdict(result) for result in job.results]
            payload["progress"] = round((job.processed / job.total) * 100) if job.total else 0
            return payload

    def prune(self, *, keep_days: int = 30, max_jobs: int = 100) -> int:
        """Remove expired/old completed jobs and their files; never remove active jobs."""
        if keep_days <= 0 or max_jobs <= 0:
            raise ValueError("Job retention limits must be greater than zero.")

        now = datetime.now(UTC)
        cutoff = now - timedelta(days=keep_days)
        removed: list[Job] = []
        with self._lock, self._connection() as connection:
            terminal = [
                job
                for job in self._jobs.values()
                if job.status in self._TERMINAL_STATUSES
            ]
            terminal.sort(key=lambda item: _parse_datetime(item.created_at))

            remove_ids = {
                job.job_id
                for job in terminal
                if _parse_datetime(job.created_at) < cutoff
            }
            remaining_count = len(self._jobs) - len(remove_ids)
            for job in terminal:
                if remaining_count <= max_jobs:
                    break
                if job.job_id not in remove_ids:
                    remove_ids.add(job.job_id)
                    remaining_count -= 1

            for job_id in remove_ids:
                job = self._jobs.pop(job_id, None)
                if job is not None:
                    removed.append(job)
                    connection.execute("DELETE FROM jobs WHERE job_id = ?", (job_id,))

        for job in removed:
            shutil.rmtree(job.workspace, ignore_errors=True)
        return len(removed)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=NORMAL")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    workspace TEXT NOT NULL,
                    status TEXT NOT NULL,
                    phase TEXT NOT NULL,
                    total INTEGER NOT NULL,
                    processed INTEGER NOT NULL,
                    added INTEGER NOT NULL,
                    skipped INTEGER NOT NULL,
                    not_found INTEGER NOT NULL,
                    duplicates INTEGER NOT NULL,
                    errors INTEGER NOT NULL,
                    results_json TEXT NOT NULL,
                    error_message TEXT,
                    created_at TEXT NOT NULL
                )"""
            )
        self._jobs: dict[str, Job] = {}

    def _load_jobs(self) -> None:
        with self._lock, self._connection() as connection:
            rows = connection.execute("SELECT * FROM jobs").fetchall()
            for row in rows:
                try:
                    result_data = json.loads(row["results_json"])
                    results = [FileResult(**item) for item in result_data]
                    job = Job(
                        job_id=row["job_id"],
                        workspace=Path(row["workspace"]),
                        status=row["status"],
                        phase=row["phase"],
                        total=row["total"],
                        processed=row["processed"],
                        added=row["added"],
                        skipped=row["skipped"],
                        not_found=row["not_found"],
                        duplicates=row["duplicates"],
                        errors=row["errors"],
                        results=results,
                        error_message=row["error_message"],
                        created_at=row["created_at"],
                    )
                except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                    # An unreadable history row must not prevent the service from starting.
                    connection.execute("DELETE FROM jobs WHERE job_id = ?", (row["job_id"],))
                    continue

                if job.status in self._ACTIVE_STATUSES:
                    job.status = "failed"
                    job.phase = "Interrupted"
                    job.error_message = (
                        "Ce traitement a été interrompu par un redémarrage du serveur. "
                        "Les fichiers d'origine restent dans le dossier du travail ; "
                        "relance un nouvel envoi pour reprendre le traitement."
                    )
                    self._save(connection, job)
                self._jobs[job.job_id] = job

    @staticmethod
    def _save(connection: sqlite3.Connection, job: Job) -> None:
        connection.execute(
            """INSERT INTO jobs (
                job_id, workspace, status, phase, total, processed, added, skipped,
                not_found, duplicates, errors, results_json, error_message, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                workspace=excluded.workspace,
                status=excluded.status,
                phase=excluded.phase,
                total=excluded.total,
                processed=excluded.processed,
                added=excluded.added,
                skipped=excluded.skipped,
                not_found=excluded.not_found,
                duplicates=excluded.duplicates,
                errors=excluded.errors,
                results_json=excluded.results_json,
                error_message=excluded.error_message,
                created_at=excluded.created_at""",
            (
                job.job_id,
                str(job.workspace),
                job.status,
                job.phase,
                job.total,
                job.processed,
                job.added,
                job.skipped,
                job.not_found,
                job.duplicates,
                job.errors,
                json.dumps([asdict(item) for item in job.results], ensure_ascii=False),
                job.error_message,
                job.created_at,
            ),
        )


def _parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed
