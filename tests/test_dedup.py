from pathlib import Path

from autolyrics.dedup import DuplicateIndex
from autolyrics.models import TrackMetadata


def _metadata(path: Path) -> TrackMetadata:
    return TrackMetadata(
        path=path,
        title="Example Song",
        artist="Example Artist",
        album="Example Album",
        duration=180.0,
    )


def test_pending_duplicate_from_another_job_is_not_claimed(tmp_path: Path) -> None:
    index = DuplicateIndex(tmp_path / "duplicates.sqlite3")
    first = tmp_path / "alice-first.mp3"
    second = tmp_path / "alice-second.mp3"
    first.write_bytes(b"same audio")
    second.write_bytes(b"same audio")

    digest, is_duplicate, previous, match = index.reserve(
        first, _metadata(first), "job-first"
    )
    assert digest
    assert not is_duplicate
    assert previous is None
    assert match is None

    second_digest, second_is_duplicate, second_previous, second_match = index.reserve(
        second, _metadata(second), "job-second"
    )

    assert second_digest == ""
    assert not second_is_duplicate
    assert second_previous is None
    assert second_match == "pending"

    index.finish(digest, successful=True, processed_path=first)
    final_digest, final_is_duplicate, final_previous, final_match = index.reserve(
        second, _metadata(second), "job-third"
    )
    assert final_digest == digest
    assert final_is_duplicate
    assert final_previous == first
    assert final_match == "sha256"


def test_duplicate_index_prunes_paths_after_ten_days(tmp_path: Path) -> None:
    from datetime import UTC, datetime, timedelta

    index = DuplicateIndex(tmp_path / "duplicates.sqlite3")
    audio = tmp_path / "track.mp3"
    audio.write_bytes(b"audio")
    digest, _, _, _ = index.reserve(audio, _metadata(audio), "job-old")
    index.finish(digest, successful=True, processed_path=audio)

    with index._connect() as connection:
        connection.execute(
            "UPDATE processed_tracks SET created_at = ? WHERE sha256 = ?",
            ((datetime.now(UTC) - timedelta(days=11)).isoformat(), digest),
        )
        connection.commit()

    assert index.prune(keep_days=10) == 1
    assert index.count() == 0
