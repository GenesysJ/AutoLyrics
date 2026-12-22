from datetime import UTC, datetime, timedelta
from pathlib import Path

from autolyrics.job_store import Job, JobStore
from autolyrics.models import FileResult


def test_job_state_and_results_survive_store_recreation(tmp_path: Path) -> None:
    database = tmp_path / "jobs.sqlite3"
    workspace = tmp_path / "jobs" / "job-1"
    workspace.mkdir(parents=True)
    store = JobStore(database)
    job = Job(job_id="job-1", workspace=workspace)
    store.add(job)
    store.update("job-1", status="running", total=1)
    store.append_result(
        "job-1",
        FileResult(
            filename="track.mp3",
            status="lyrics_added",
            message="Lyrics verified",
            source="LRCLIB",
            confidence=99.0,
            verification_passed=True,
        ),
    )
    store.update("job-1", status="completed", phase="Ready to download")

    restored = JobStore(database)
    result = restored.get("job-1")

    assert result is not None
    assert result.status == "completed"
    assert result.processed == 1
    assert result.added == 1
    assert result.results[0].filename == "track.mp3"
    assert restored.as_dict(result)["progress"] == 100


def test_running_jobs_are_marked_interrupted_after_restart(tmp_path: Path) -> None:
    database = tmp_path / "jobs.sqlite3"
    workspace = tmp_path / "jobs" / "job-running"
    workspace.mkdir(parents=True)
    store = JobStore(database)
    store.add(Job(job_id="job-running", workspace=workspace))
    store.update("job-running", status="running", phase="Processing", total=4, processed=2)

    restored = JobStore(database)
    result = restored.get("job-running")

    assert result is not None
    assert result.status == "failed"
    assert result.phase == "Interrupted"
    assert result.processed == 2
    assert "redémarrage" in (result.error_message or "")


def test_prune_removes_expired_job_records_and_workspace(tmp_path: Path) -> None:
    database = tmp_path / "jobs.sqlite3"
    workspace = tmp_path / "jobs" / "old-job"
    workspace.mkdir(parents=True)
    (workspace / "result.zip").write_bytes(b"archive")
    store = JobStore(database)
    old_date = (datetime.now(UTC) - timedelta(days=60)).isoformat()
    job = Job(job_id="old-job", workspace=workspace, status="completed", created_at=old_date)
    store.add(job)

    removed = store.prune(keep_days=30, max_jobs=100)

    assert removed == 1
    assert store.get("old-job") is None
    assert not workspace.exists()
