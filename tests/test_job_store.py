from datetime import UTC, datetime, timedelta
from pathlib import Path

from autolyrics.job_store import Job, JobStore
from autolyrics.models import FileResult


def test_job_state_and_results_survive_store_recreation(tmp_path: Path) -> None:
    database = tmp_path / "jobs.sqlite3"
    workspace = tmp_path / "users" / "alice" / "jobs" / "job-1"
    workspace.mkdir(parents=True)
    store = JobStore(database)
    job = Job(job_id="job-1", workspace=workspace, user_id="alice")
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
    result = restored.get("job-1", "alice")

    assert result is not None
    assert result.status == "completed"
    assert result.processed == 1
    assert result.added == 1
    assert result.results[0].filename == "track.mp3"
    assert restored.as_dict(result)["progress"] == 100


def test_running_jobs_are_marked_interrupted_after_restart(tmp_path: Path) -> None:
    database = tmp_path / "jobs.sqlite3"
    workspace = tmp_path / "users" / "alice" / "jobs" / "job-running"
    workspace.mkdir(parents=True)
    store = JobStore(database)
    store.add(Job(job_id="job-running", workspace=workspace, user_id="alice"))
    store.update("job-running", status="running", phase="Processing", total=4, processed=2)

    restored = JobStore(database)
    result = restored.get("job-running", "alice")

    assert result is not None
    assert result.status == "failed"
    assert result.phase == "Interrupted"
    assert result.processed == 2
    assert "redémarrage" in (result.error_message or "")


def test_prune_removes_expired_job_records_and_workspace(tmp_path: Path) -> None:
    database = tmp_path / "jobs.sqlite3"
    workspace = tmp_path / "users" / "alice" / "jobs" / "old-job"
    workspace.mkdir(parents=True)
    (workspace / "alice_20260101_120000_deadbeef.zip").write_bytes(b"archive")
    store = JobStore(database)
    old_date = (datetime.now(UTC) - timedelta(days=11)).isoformat()
    job = Job(
        job_id="old-job",
        workspace=workspace,
        user_id="alice",
        status="completed",
        output_filename="alice_20260101_120000_deadbeef.zip",
        created_at=old_date,
    )
    store.add(job)

    removed = store.prune(keep_days=10, max_jobs_per_user=100)

    assert removed == 1
    assert store.get("old-job", "alice") is None
    assert not workspace.exists()


def test_job_history_is_isolated_between_users(tmp_path: Path) -> None:
    database = tmp_path / "jobs.sqlite3"
    store = JobStore(database)
    alice_workspace = tmp_path / "alice-job"
    bob_workspace = tmp_path / "bob-job"
    alice_workspace.mkdir()
    bob_workspace.mkdir()
    store.add(Job(job_id="alice-job", workspace=alice_workspace, user_id="alice"))
    store.add(Job(job_id="bob-job", workspace=bob_workspace, user_id="bob"))

    assert store.get("alice-job", "bob") is None
    assert [job.job_id for job in store.list_for_user("alice")] == ["alice-job"]
    assert store.count_active("bob") == 1
