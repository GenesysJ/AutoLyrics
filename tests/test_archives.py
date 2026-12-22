import tarfile
import zipfile
from pathlib import Path

import pytest

from autolyrics.archives import (
    UnsafeArchiveError,
    add_uploaded_file,
    create_output_archive,
    extract_archive,
    safe_relative_path,
)
from autolyrics.config import Settings


def test_archive_temporary_name_does_not_overwrite_uploaded_file(tmp_path: Path) -> None:
    from io import BytesIO

    existing_temporary_name = tmp_path / ".upload-songs.zip"
    existing_temporary_name.write_bytes(b"keep this file")

    archive_buffer = BytesIO()
    with zipfile.ZipFile(archive_buffer, "w") as archive:
        archive.writestr("track.mp3", b"audio data")
    archive_buffer.seek(0)

    extracted = add_uploaded_file(
        archive_buffer,
        "songs.zip",
        tmp_path,
        _settings(tmp_path),
    )

    assert extracted == 1
    assert (tmp_path / "track.mp3").read_bytes() == b"audio data"
    assert existing_temporary_name.read_bytes() == b"keep this file"
    assert not (tmp_path / ".upload-songs (2).zip").exists()


def test_rejects_parent_traversal() -> None:
    with pytest.raises(UnsafeArchiveError):
        safe_relative_path("../../outside.txt")


def test_rejects_null_bytes_and_control_characters_in_paths() -> None:
    with pytest.raises(UnsafeArchiveError):
        safe_relative_path("Artist/track\x00.mp3")
    with pytest.raises(UnsafeArchiveError):
        safe_relative_path("Artist/track\n.mp3")


def test_rejects_absolute_windows_path() -> None:
    with pytest.raises(UnsafeArchiveError):
        safe_relative_path(r"C:\\Windows\\system.ini")


def test_allows_tar_root_directory_marker() -> None:
    assert safe_relative_path("./") == Path(".")


def test_extracts_zip_contents(tmp_path: Path) -> None:
    archive_path = tmp_path / "music.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("Artist/track.mp3", b"audio bytes")
        archive.writestr("readme.txt", b"notes")
    settings = _settings(tmp_path)
    output = tmp_path / "out"
    count = extract_archive(archive_path, output, settings)
    assert count == 2
    assert (output / "Artist/track.mp3").read_bytes() == b"audio bytes"
    assert (output / "readme.txt").read_bytes() == b"notes"


def test_rejects_zip_slip(tmp_path: Path) -> None:
    archive_path = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("../escape.txt", b"bad")
    with pytest.raises(UnsafeArchiveError):
        extract_archive(archive_path, tmp_path / "out", _settings(tmp_path))
    assert not (tmp_path / "escape.txt").exists()


def test_extracts_tar_archives_with_dot_root(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "song.mp3").write_bytes(b"audio")
    archive_path = tmp_path / "music.tar.gz"
    with tarfile.open(archive_path, "w:gz") as archive:
        archive.add(source, arcname=".")
    output = tmp_path / "tar-output"
    count = extract_archive(archive_path, output, _settings(tmp_path))
    assert count == 1
    assert (output / "song.mp3").read_bytes() == b"audio"


def test_output_archive_contains_every_file(tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "Artist").mkdir(parents=True)
    (source / "Artist" / "song.mp3").write_bytes(b"tagged")
    (source / "not-audio.txt").write_text("preserved", encoding="utf-8")
    output = tmp_path / "result.zip"
    create_output_archive(source, output)
    with zipfile.ZipFile(output) as archive:
        assert set(archive.namelist()) == {"Artist/song.mp3", "not-audio.txt"}


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path,
        lrclib_app_id=None,
        lrclib_api_key=None,
        user_agent="test/1.0 (https://example.test)",
        enable_lyrics_ovh=False,
        enable_lyricsdb=False,
        max_upload_bytes=100_000,
        max_extracted_bytes=100_000,
        max_archive_files=100,
        max_upload_files=100,
        http_timeout_seconds=1.0,
        provider_delay_seconds=0.0,
        enable_musicbrainz=True,
        musicbrainz_delay_seconds=1.0,
    )
