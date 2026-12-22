"""Application settings loaded from environment variables."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _get_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().casefold() in {"1", "true", "yes", "on"}


def _get_int(name: str, default: int) -> int:
    value = os.getenv(name)
    return default if value is None else int(value)


def _get_float(name: str, default: float) -> float:
    value = os.getenv(name)
    return default if value is None else float(value)


@dataclass(frozen=True, slots=True)
class Settings:
    """Immutable runtime settings."""

    data_dir: Path
    lrclib_app_id: str | None
    lrclib_api_key: str | None
    user_agent: str
    enable_lyrics_ovh: bool
    enable_lyricsdb: bool
    max_upload_bytes: int
    max_extracted_bytes: int
    max_archive_files: int
    max_upload_files: int
    http_timeout_seconds: float
    provider_delay_seconds: float
    enable_musicbrainz: bool
    musicbrainz_delay_seconds: float
    auth_username: str | None = None
    auth_password: str | None = None
    job_retention_days: int = 30
    max_stored_jobs: int = 100

    def __post_init__(self) -> None:
        """Reject unsafe or nonsensical resource, network and auth settings."""
        positive_limits = {
            "max_upload_bytes": self.max_upload_bytes,
            "max_extracted_bytes": self.max_extracted_bytes,
            "max_archive_files": self.max_archive_files,
            "max_upload_files": self.max_upload_files,
            "job_retention_days": self.job_retention_days,
            "max_stored_jobs": self.max_stored_jobs,
        }
        for name, value in positive_limits.items():
            if value <= 0:
                raise ValueError(f"{name} must be greater than zero.")
        if not math.isfinite(self.http_timeout_seconds) or self.http_timeout_seconds <= 0:
            raise ValueError("http_timeout_seconds must be a finite positive number.")
        if not math.isfinite(self.provider_delay_seconds) or self.provider_delay_seconds < 0:
            raise ValueError("provider_delay_seconds must be a finite non-negative number.")
        if (
            not math.isfinite(self.musicbrainz_delay_seconds)
            or self.musicbrainz_delay_seconds < 1.0
        ):
            raise ValueError("musicbrainz_delay_seconds must be at least one second.")
        if not self.user_agent.strip():
            raise ValueError("user_agent must not be empty.")

        if bool(self.auth_username) != bool(self.auth_password):
            raise ValueError("AUTOLYRICS_USERNAME and AUTOLYRICS_PASSWORD must be set together.")
        if self.auth_password is not None and len(self.auth_password) < 12:
            raise ValueError("AUTOLYRICS_PASSWORD must contain at least 12 characters.")

    @classmethod
    def from_env(cls) -> Settings:
        """Build settings from environment variables."""
        app_id = os.getenv("LRCLIB_APP_ID", "").strip() or None
        api_key = os.getenv("LRCLIB_API_KEY", "").strip() or None
        username = os.getenv("AUTOLYRICS_USERNAME", "").strip() or None
        password = os.getenv("AUTOLYRICS_PASSWORD", "") or None
        return cls(
            data_dir=Path(os.getenv("DATA_DIR", "./data")).expanduser(),
            lrclib_app_id=app_id,
            lrclib_api_key=api_key,
            user_agent=os.getenv(
                "AUTOLYRICS_USER_AGENT",
                "AutoLyrics/2.2.0 (https://github.com/GenesysJ/AutoLyrics)",
            ),
            enable_lyrics_ovh=_get_bool("ENABLE_LYRICS_OVH", True),
            enable_lyricsdb=_get_bool("ENABLE_LYRICSDB", True),
            max_upload_bytes=_get_int("MAX_UPLOAD_BYTES", 2 * 1024**3),
            max_extracted_bytes=_get_int("MAX_EXTRACTED_BYTES", 5 * 1024**3),
            max_archive_files=_get_int("MAX_ARCHIVE_FILES", 10_000),
            max_upload_files=_get_int("MAX_UPLOAD_FILES", 5_000),
            http_timeout_seconds=_get_float("HTTP_TIMEOUT_SECONDS", 12.0),
            provider_delay_seconds=_get_float("PROVIDER_DELAY_SECONDS", 0.75),
            enable_musicbrainz=_get_bool("ENABLE_MUSICBRAINZ", True),
            musicbrainz_delay_seconds=_get_float("MUSICBRAINZ_DELAY_SECONDS", 1.05),
            auth_username=username,
            auth_password=password,
            job_retention_days=_get_int("JOB_RETENTION_DAYS", 30),
            max_stored_jobs=_get_int("MAX_STORED_JOBS", 100),
        )


settings = Settings.from_env()
