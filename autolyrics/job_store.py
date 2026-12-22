"""SQLite-backed, user-scoped job registry with ten-day retention."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import threading
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

from autolyrics.models import FileResult


@dataclass(slots=True)
class Job:
    """Processing job state shared by request handlers and worker threads."""

    job_id: str
    workspace: Path
    user_id: str = "legacy"
    output_filename: str | None = None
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
    """Thread-safe SQLite registry with explicit per-user access checks."""

    _ACTIVE_STATUSES: ClassVar[frozenset[str]] = frozenset({"queued", "running", "packaging"})
    _TERMINAL_STATUSES: ClassVar[frozenset[str]] = frozenset({"completed", "failed"})

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        self.database_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._lock = threading.RLock()
        self._reservations_per_user: dict[str, int] = defaultdict(int)
        self._reservations_total = 0
        self._initialize()
        self._load_jobs()

    def add(self, job: Job) -> None:
        with self._lock, self._connection() as connection:
            self._jobs[job.job_id] = job
            self._save(connection, job)
            for position, result in enumerate(job.results):
                self._save_result(connection, job.job_id, position, result)

    def get(self, job_id: str, user_id: str | None = None) -> Job | None:
        """Return a job only when it belongs to the requested account."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or (user_id is not None and job.user_id != user_id):
                return None
            return job

    def list_for_user(self, user_id: str, *, limit: int = 50) -> list[Job]:
        with self._lock:
            jobs = [job for job in self._jobs.values() if job.user_id == user_id]
            jobs.sort(key=lambda item: _parse_datetime(item.created_at), reverse=True)
            return jobs[:limit]

    def count_active(self, user_id: str | None = None) -> int:
        with self._lock:
            return sum(
                1
                for job in self._jobs.values()
                if job.status in self._ACTIVE_STATUSES
                and (user_id is None or job.user_id == user_id)
            )

    def reserve_slot(
        self,
        user_id: str,
        *,
        max_per_user: int,
        max_total: int,
    ) -> str | None:
        """Atomically reserve capacity before accepting a new background job."""
        with self._lock:
            active_total = sum(
                1 for job in self._jobs.values() if job.status in self._ACTIVE_STATUSES
            )
            active_user = sum(
                1
                for job in self._jobs.values()
                if job.user_id == user_id and job.status in self._ACTIVE_STATUSES
            )
            if active_user + self._reservations_per_user[user_id] >= max_per_user:
                return "user"
            if active_total + self._reservations_total >= max_total:
                return "global"
            self._reservations_per_user[user_id] += 1
            self._reservations_total += 1
            return None

    def release_slot(self, user_id: str) -> None:
        """Release a previously reserved job slot."""
        with self._lock:
            reserved = self._reservations_per_user.get(user_id, 0)
            if reserved <= 0:
                return
            if reserved == 1:
                self._reservations_per_user.pop(user_id, None)
            else:
                self._reservations_per_user[user_id] = reserved - 1
            self._reservations_total = max(0, self._reservations_total - 1)

    def update(self, job_id: str, **changes: Any) -> None:
        with self._lock, self._connection() as connection:
            job = self._jobs.get(job_id)
            if job is None:
                return
            for key, value in changes.items():
                if key in {"job_id", "user_id", "workspace", "created_at"}:
                    raise AttributeError(f"Job field cannot be changed: {key}")
                if not hasattr(job, key):
                    raise AttributeError(f"Unknown job field: {key}")
                setattr(job, key, value)
            self._save(connection, job)

    def append_result(self, job_id: str, result: FileResult) -> bool:
        with self._lock, self._connection() as connection:
            job = self._jobs.get(job_id)
            if job is None or job.status not in self._ACTIVE_STATUSES:
                return False
            position = len(job.results)
            self._save_result(connection, job_id, position, result)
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
            return True

    def as_dict(self, job: Job, *, include_results: bool = True) -> dict[str, Any]:
        with self._lock:
            payload: dict[str, Any] = {
                "job_id": job.job_id,
                "user_id": job.user_id,
                "output_filename": job.output_filename,
                "status": job.status,
                "phase": job.phase,
                "total": job.total,
                "processed": job.processed,
                "added": job.added,
                "skipped": job.skipped,
                "not_found": job.not_found,
                "duplicates": job.duplicates,
                "errors": job.errors,
                "error_message": job.error_message,
                "created_at": job.created_at,
                "progress": round((job.processed / job.total) * 100) if job.total else 0,
            }
            if include_results:
                payload["results"] = [asdict(result) for result in job.results]
            return payload

    def prune(self, *, keep_days: int = 10, max_jobs_per_user: int = 100) -> int:
        """Remove expired jobs and cap each user's retained history."""
        if not 1 <= keep_days <= 10 or max_jobs_per_user <= 0:
            raise ValueError("Retention must be 1-10 days and the per-user job limit positive.")

        cutoff = datetime.now(UTC) - timedelta(days=keep_days)
        removed: list[Job] = []
        with self._lock, self._connection() as connection:
            expired = [job for job in self._jobs.values() if _is_expired(job, cutoff)]
            remove_ids = {job.job_id for job in expired}
            terminal = [
                job
                for job in self._jobs.values()
                if job.status in self._TERMINAL_STATUSES and job.job_id not in remove_ids
            ]
            terminal.sort(key=lambda item: _parse_datetime(item.created_at))

            by_user: dict[str, list[Job]] = defaultdict(list)
            for job in terminal:
                by_user[job.user_id].append(job)

            for user_jobs in by_user.values():
                excess = len(user_jobs) - max_jobs_per_user
                if excess > 0:
                    remove_ids.update(job.job_id for job in user_jobs[:excess])

            for job_id in remove_ids:
                expired_job = self._jobs.get(job_id)
                if expired_job is not None:
                    del self._jobs[job_id]
                    removed.append(expired_job)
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
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA secure_delete=ON")
            try:
                os.chmod(self.database_path, 0o600)
            except OSError:
                pass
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
                    user_id TEXT NOT NULL DEFAULT 'legacy',
                    output_filename TEXT,
                    status TEXT NOT NULL,
                    phase TEXT NOT NULL,
                    total INTEGER NOT NULL,
                    processed INTEGER NOT NULL,
                    added INTEGER NOT NULL,
                    skipped INTEGER NOT NULL,
                    not_found INTEGER NOT NULL,
                    duplicates INTEGER NOT NULL,
                    errors INTEGER NOT NULL,
                    results_json TEXT NOT NULL DEFAULT '[]',
                    error_message TEXT,
                    created_at TEXT NOT NULL
                )"""
            )
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(jobs)")}
            migrations = {
                "user_id": ("ALTER TABLE jobs ADD COLUMN user_id TEXT NOT NULL DEFAULT 'legacy'"),
                "output_filename": "ALTER TABLE jobs ADD COLUMN output_filename TEXT",
                "results_json": _RESULTS_JSON_MIGRATION,
            }
            for column, statement in migrations.items():
                if column not in columns:
                    connection.execute(statement)
            connection.execute(
                """CREATE TABLE IF NOT EXISTS job_results (
                    job_id TEXT NOT NULL,
                    position INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY(job_id, position),
                    FOREIGN KEY(job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
                )"""
            )
            connection.execute("CREATE INDEX IF NOT EXISTS idx_jobs_created_at ON jobs(created_at)")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_user_created ON jobs(user_id, created_at)"
            )
            connection.execute("CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status)")
        self._jobs: dict[str, Job] = {}

    def _load_jobs(self) -> None:
        with self._lock, self._connection() as connection:
            rows = connection.execute("SELECT * FROM jobs").fetchall()
            result_rows = connection.execute(
                "SELECT job_id, position, payload_json FROM job_results ORDER BY position"
            ).fetchall()
            results_by_job: dict[str, list[FileResult]] = {}
            for result_row in result_rows:
                try:
                    result = FileResult(**json.loads(result_row["payload_json"]))
                except (TypeError, ValueError, json.JSONDecodeError):
                    continue
                results_by_job.setdefault(result_row["job_id"], []).append(result)

            for row in rows:
                try:
                    results = results_by_job.get(row["job_id"], [])
                    if not results and row["results_json"] and row["results_json"] != "[]":
                        legacy = json.loads(row["results_json"])
                        results = [FileResult(**item) for item in legacy]
                        for position, result in enumerate(results):
                            self._save_result(connection, row["job_id"], position, result)

                    job = Job(
                        job_id=row["job_id"],
                        workspace=Path(row["workspace"]),
                        user_id=row["user_id"],
                        output_filename=row["output_filename"],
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
                    connection.execute("DELETE FROM jobs WHERE job_id = ?", (row["job_id"],))
                    continue

                if job.status in self._ACTIVE_STATUSES:
                    job.status = "failed"
                    job.phase = "Interrupted"
                    job.error_message = (
                        "Ce traitement a été interrompu par un redémarrage du serveur. "
                        "Les fichiers conservés dans le délai de rétention peuvent être "
                        "renvoyés pour relancer le traitement."
                    )
                    self._save(connection, job)
                self._jobs[job.job_id] = job

    @staticmethod
    def _save(connection: sqlite3.Connection, job: Job) -> None:
        connection.execute(
            """INSERT INTO jobs (
                job_id, workspace, user_id, output_filename, status, phase, total,
                processed, added, skipped, not_found, duplicates, errors,
                results_json, error_message, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                workspace=excluded.workspace,
                user_id=excluded.user_id,
                output_filename=excluded.output_filename,
                status=excluded.status,
                phase=excluded.phase,
                total=excluded.total,
                processed=excluded.processed,
                added=excluded.added,
                skipped=excluded.skipped,
                not_found=excluded.not_found,
                duplicates=excluded.duplicates,
                errors=excluded.errors,
                error_message=excluded.error_message,
                created_at=excluded.created_at""",
            (
                job.job_id,
                str(job.workspace),
                job.user_id,
                job.output_filename,
                job.status,
                job.phase,
                job.total,
                job.processed,
                job.added,
                job.skipped,
                job.not_found,
                job.duplicates,
                job.errors,
                job.error_message,
                job.created_at,
            ),
        )

    @staticmethod
    def _save_result(
        connection: sqlite3.Connection,
        job_id: str,
        position: int,
        result: FileResult,
    ) -> None:
        connection.execute(
            """INSERT OR REPLACE INTO job_results (job_id, position, payload_json)
               VALUES (?, ?, ?)""",
            (
                job_id,
                position,
                json.dumps(asdict(result), ensure_ascii=False),
            ),
        )


_RESULTS_JSON_MIGRATION = "ALTER TABLE jobs ADD COLUMN results_json TEXT NOT NULL DEFAULT " + "'[]'"


def _is_expired(job: Job, cutoff: datetime) -> bool:
    return _parse_datetime(job.created_at) < cutoff


def _parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed
