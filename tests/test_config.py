from dataclasses import replace
from pathlib import Path

import pytest

from autolyrics.config import Settings


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path,
        lrclib_app_id=None,
        lrclib_api_key=None,
        user_agent="AutoLyricsTest/1.0 (https://example.test)",
        enable_lyrics_ovh=True,
        enable_lyricsdb=True,
        max_upload_bytes=100_000,
        max_extracted_bytes=100_000,
        max_archive_files=100,
        max_upload_files=100,
        http_timeout_seconds=1.0,
        provider_delay_seconds=0.0,
        enable_musicbrainz=True,
        musicbrainz_delay_seconds=1.0,
    )


def test_settings_reject_non_positive_limits(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="max_upload_bytes"):
        replace(_settings(tmp_path), max_upload_bytes=0)


def test_settings_reject_non_finite_network_values(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="http_timeout_seconds"):
        replace(_settings(tmp_path), http_timeout_seconds=float("nan"))
