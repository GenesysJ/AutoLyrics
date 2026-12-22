"""Thread-safe in-memory job registry used by the small single-container web app."""

from __future__ import annotations

import threading
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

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
    """A lock-protected registry for jobs in this container process."""

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.RLock()

    def add(self, job: Job) -> None:
        with self._lock:
            self._jobs[job.job_id] = job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def update(self, job_id: str, **changes: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                for key, value in changes.items():
                    setattr(job, key, value)

    def append_result(self, job_id: str, result: FileResult) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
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

    def as_dict(self, job: Job) -> dict[str, Any]:
        with self._lock:
            payload = asdict(job)
            payload.pop("workspace", None)
            payload["results"] = [asdict(result) for result in job.results]
            payload["progress"] = round((job.processed / job.total) * 100) if job.total else 0
            return payload


job_store = JobStore()
