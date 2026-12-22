from pathlib import Path

from autolyrics.models import LyricsCandidate, TrackMetadata
from autolyrics.processor import LyricsProcessor


class StaticProvider:
    def __init__(self, candidate: LyricsCandidate | None) -> None:
        self.candidate = candidate
        self.name = "test"

    def find(self, track: TrackMetadata) -> LyricsCandidate | None:
        return self.candidate

    def close(self) -> None:
        pass


def test_candidate_without_lyrics_does_not_block_a_fallback_provider() -> None:
    track = TrackMetadata(Path("track.mp3"), "Example Song", "Example Artist", "", None)
    empty_candidate = LyricsCandidate(
        "Example Song", "Example Artist", "", None, None, None, False, "empty"
    )
    lyrics_candidate = LyricsCandidate(
        "Example Song", "Example Artist", "", None, "Found lyrics", None, False, "fallback"
    )
    processor = LyricsProcessor.__new__(LyricsProcessor)
    processor.providers = [StaticProvider(empty_candidate), StaticProvider(lyrics_candidate)]

    candidate, confidence = processor._find_candidate(track)

    assert candidate is lyrics_candidate
    assert confidence == 100.0


def _make_tagged_mp3(
    path: Path,
    *,
    title: str = "Example Song",
    artist: str = "Example Artist",
) -> None:
    from mutagen.id3 import ID3, TIT2, TPE1

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((b"\xff\xfb\x90\x64" + (b"\x00" * 413)) * 4)
    tags = ID3()
    tags.add(TIT2(encoding=3, text=title))
    tags.add(TPE1(encoding=3, text=artist))
    tags.save(path, v2_version=3)


def test_failed_read_after_write_verification_rolls_back_original_file(
    tmp_path, monkeypatch
) -> None:
    from autolyrics.audio import read_existing_lyrics
    from autolyrics.models import ProcessingOptions

    path = tmp_path / "track.mp3"
    _make_tagged_mp3(path)
    original_bytes = path.read_bytes()
    candidate = LyricsCandidate(
        "Example Song", "Example Artist", "", None, "These are lyrics", None, False, "test"
    )
    processor = LyricsProcessor.__new__(LyricsProcessor)
    processor.providers = [StaticProvider(candidate)]

    monkeypatch.setattr("autolyrics.processor.verify_lyrics_write", lambda *_args, **_kwargs: False)
    result, _digest = processor._process_one(
        path,
        tmp_path,
        ProcessingOptions(skip_duplicates=False, enrich_metadata=False),
        "job-test",
    )

    assert result.status == "error"
    assert result.verification_passed is False
    assert path.read_bytes() == original_bytes
    assert read_existing_lyrics(path) == ""
    assert not list(tmp_path.glob("*.autolyrics-backup"))


def test_same_upload_exact_duplicates_reuse_the_verified_result(tmp_path) -> None:
    from autolyrics.audio import read_existing_lyrics
    from autolyrics.config import Settings
    from autolyrics.models import ProcessingOptions

    root = tmp_path / "input"
    root.mkdir()
    first = root / "first.mp3"
    second = root / "second.mp3"
    _make_tagged_mp3(first)
    second.write_bytes(first.read_bytes())

    settings = Settings(
        data_dir=tmp_path / "data",
        lrclib_app_id=None,
        lrclib_api_key=None,
        user_agent="AutoLyricsTest/1.0 (https://example.test)",
        enable_lyrics_ovh=False,
        enable_lyricsdb=False,
        max_upload_bytes=100_000,
        max_extracted_bytes=100_000,
        max_archive_files=100,
        max_upload_files=100,
        http_timeout_seconds=1,
        provider_delay_seconds=0,
        enable_musicbrainz=False,
        musicbrainz_delay_seconds=1,
    )
    processor = LyricsProcessor.__new__(LyricsProcessor)
    processor.settings = settings
    processor.providers = [
        StaticProvider(
            LyricsCandidate(
                "Example Song", "Example Artist", "", None, "Verified lyrics", None, False, "test"
            )
        )
    ]
    from autolyrics.dedup import DuplicateIndex

    processor.duplicate_index = DuplicateIndex(settings.data_dir / "duplicates.sqlite3")

    summary = processor.process_directory(
        root,
        ProcessingOptions(skip_duplicates=True, enrich_metadata=False),
        job_id="same-upload",
    )

    assert [item.status for item in summary.results] == ["lyrics_added", "duplicate"]
    assert summary.added == 1
    assert summary.duplicates == 1
    assert read_existing_lyrics(first) == "Verified lyrics"
    assert read_existing_lyrics(second) == "Verified lyrics"


def test_persistent_duplicate_index_reuses_previous_enriched_file(tmp_path) -> None:
    from autolyrics.audio import read_existing_lyrics
    from autolyrics.config import Settings
    from autolyrics.models import ProcessingOptions
    from autolyrics.dedup import DuplicateIndex

    root = tmp_path / "first-job"
    root.mkdir()
    first = root / "first.mp3"
    _make_tagged_mp3(first)
    original_bytes = first.read_bytes()
    settings = Settings(
        data_dir=tmp_path / "data",
        lrclib_app_id=None,
        lrclib_api_key=None,
        user_agent="AutoLyricsTest/1.0 (https://example.test)",
        enable_lyrics_ovh=False,
        enable_lyricsdb=False,
        max_upload_bytes=100_000,
        max_extracted_bytes=100_000,
        max_archive_files=100,
        max_upload_files=100,
        http_timeout_seconds=1,
        provider_delay_seconds=0,
        enable_musicbrainz=False,
        musicbrainz_delay_seconds=1,
    )
    provider = StaticProvider(
        LyricsCandidate(
            "Example Song", "Example Artist", "", None,
            "Verified lyrics", None, False, "test"
        )
    )
    first_processor = LyricsProcessor.__new__(LyricsProcessor)
    first_processor.settings = settings
    first_processor.providers = [provider]
    first_processor.duplicate_index = DuplicateIndex(settings.data_dir / "duplicates.sqlite3")
    first_summary = first_processor.process_directory(
        root,
        ProcessingOptions(skip_duplicates=True, enrich_metadata=False),
        job_id="first-job",
    )
    assert first_summary.results[0].status == "lyrics_added"

    second_root = tmp_path / "second-job"
    second_root.mkdir()
    second = second_root / "redropped.mp3"
    second.write_bytes(original_bytes)
    second_processor = LyricsProcessor.__new__(LyricsProcessor)
    second_processor.settings = settings
    second_processor.providers = [provider]
    second_processor.duplicate_index = DuplicateIndex(settings.data_dir / "duplicates.sqlite3")
    second_summary = second_processor.process_directory(
        second_root,
        ProcessingOptions(skip_duplicates=True, enrich_metadata=False),
        job_id="second-job",
    )

    assert second_summary.results[0].status == "duplicate"
    assert read_existing_lyrics(second) == "Verified lyrics"


def test_reencoded_metadata_duplicate_receives_lyrics_without_replacing_audio(tmp_path) -> None:
    from mutagen.id3 import ID3, TXXX

    from autolyrics.audio import read_existing_lyrics
    from autolyrics.config import Settings
    from autolyrics.models import ProcessingOptions
    from autolyrics.dedup import DuplicateIndex

    root = tmp_path / "input"
    root.mkdir()
    first = root / "first.mp3"
    second = root / "reencoded.mp3"
    _make_tagged_mp3(first)
    second.write_bytes(first.read_bytes())
    second_tags = ID3(second)
    second_tags.add(TXXX(encoding=3, desc="EncodingNote", text="Different encoding metadata"))
    second_tags.save(second, v2_version=3)
    second_original = second.read_bytes()

    settings = Settings(
        data_dir=tmp_path / "data",
        lrclib_app_id=None,
        lrclib_api_key=None,
        user_agent="AutoLyricsTest/1.0 (https://example.test)",
        enable_lyrics_ovh=False,
        enable_lyricsdb=False,
        max_upload_bytes=100_000,
        max_extracted_bytes=100_000,
        max_archive_files=100,
        max_upload_files=100,
        http_timeout_seconds=1,
        provider_delay_seconds=0,
        enable_musicbrainz=False,
        musicbrainz_delay_seconds=1,
    )
    processor = LyricsProcessor.__new__(LyricsProcessor)
    processor.settings = settings
    processor.providers = [
        StaticProvider(
            LyricsCandidate(
                "Example Song", "Example Artist", "", None, "Verified lyrics", None, False, "test"
            )
        )
    ]
    processor.duplicate_index = DuplicateIndex(settings.data_dir / "duplicates.sqlite3")

    summary = processor.process_directory(
        root,
        ProcessingOptions(skip_duplicates=True, enrich_metadata=False),
        job_id="same-upload-reencoded",
    )

    assert [item.status for item in summary.results] == ["lyrics_added", "duplicate"]
    assert read_existing_lyrics(first) == "Verified lyrics"
    assert read_existing_lyrics(second) == "Verified lyrics"
    assert second.read_bytes() != second_original
    assert ID3(second).getall("TXXX:EncodingNote")


def test_persistent_duplicate_index_remembers_no_match_attempts(tmp_path) -> None:
    from autolyrics.config import Settings
    from autolyrics.dedup import DuplicateIndex
    from autolyrics.models import ProcessingOptions

    settings = Settings(
        data_dir=tmp_path / "data",
        lrclib_app_id=None,
        lrclib_api_key=None,
        user_agent="AutoLyricsTest/1.0 (https://example.test)",
        enable_lyrics_ovh=False,
        enable_lyricsdb=False,
        max_upload_bytes=100_000,
        max_extracted_bytes=100_000,
        max_archive_files=100,
        max_upload_files=100,
        http_timeout_seconds=1,
        provider_delay_seconds=0,
        enable_musicbrainz=False,
        musicbrainz_delay_seconds=1,
    )
    database = settings.data_dir / "duplicates.sqlite3"
    original_root = tmp_path / "first-job"
    original_root.mkdir()
    original = original_root / "track.mp3"
    _make_tagged_mp3(original)
    original_bytes = original.read_bytes()

    first_processor = LyricsProcessor.__new__(LyricsProcessor)
    first_processor.settings = settings
    first_processor.providers = [StaticProvider(None)]
    first_processor.duplicate_index = DuplicateIndex(database)
    first_summary = first_processor.process_directory(
        original_root,
        ProcessingOptions(skip_duplicates=True, enrich_metadata=False),
        job_id="first-no-match",
    )
    assert first_summary.results[0].status == "not_found"
    assert first_processor.duplicate_index.count() == 1

    second_root = tmp_path / "second-job"
    second_root.mkdir()
    redropped = second_root / "track-again.mp3"
    redropped.write_bytes(original_bytes)
    second_processor = LyricsProcessor.__new__(LyricsProcessor)
    second_processor.settings = settings
    second_processor.providers = []
    second_processor.duplicate_index = DuplicateIndex(database)
    second_summary = second_processor.process_directory(
        second_root,
        ProcessingOptions(skip_duplicates=True, enrich_metadata=False),
        job_id="second-no-match",
    )

    assert second_summary.results[0].status == "duplicate"
    assert redropped.read_bytes() == original_bytes
