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
    job_retention_days: int = 10
    max_stored_jobs_per_user: int = 100
    session_lifetime_days: int = 7
    allow_registration: bool = True
    cookie_secure: bool = True
    max_concurrent_jobs: int = 2
    max_active_jobs_per_user: int = 2
    max_pending_jobs: int = 4
    max_concurrent_uploads: int = 2
    max_concurrent_uploads_per_user: int = 1
    max_user_storage_bytes: int = 20 * 1024**3
    max_total_storage_bytes: int = 100 * 1024**3

    def __post_init__(self) -> None:
        """Reject unsafe or nonsensical resource, network and retention settings."""
        positive_limits = {
            "max_upload_bytes": self.max_upload_bytes,
            "max_extracted_bytes": self.max_extracted_bytes,
            "max_archive_files": self.max_archive_files,
            "max_upload_files": self.max_upload_files,
            "max_stored_jobs_per_user": self.max_stored_jobs_per_user,
            "session_lifetime_days": self.session_lifetime_days,
            "max_concurrent_jobs": self.max_concurrent_jobs,
            "max_active_jobs_per_user": self.max_active_jobs_per_user,
            "max_pending_jobs": self.max_pending_jobs,
            "max_concurrent_uploads": self.max_concurrent_uploads,
            "max_concurrent_uploads_per_user": self.max_concurrent_uploads_per_user,
            "max_user_storage_bytes": self.max_user_storage_bytes,
            "max_total_storage_bytes": self.max_total_storage_bytes,
        }
        for name, value in positive_limits.items():
            if value <= 0:
                raise ValueError(f"{name} must be greater than zero.")
        if self.job_retention_days < 1 or self.job_retention_days > 10:
            raise ValueError("job_retention_days must be between 1 and 10 days.")
        if self.session_lifetime_days > 30:
            raise ValueError("session_lifetime_days must not exceed 30 days.")
        if self.max_concurrent_jobs > 8:
            raise ValueError("max_concurrent_jobs must not exceed 8.")
        if self.max_concurrent_uploads > 8:
            raise ValueError("max_concurrent_uploads must not exceed 8.")
        if self.max_concurrent_uploads_per_user > self.max_concurrent_uploads:
            raise ValueError(
                "max_concurrent_uploads_per_user must not exceed max_concurrent_uploads."
            )
        if self.max_total_storage_bytes < self.max_user_storage_bytes:
            raise ValueError("max_total_storage_bytes must be at least max_user_storage_bytes.")
        if self.max_active_jobs_per_user > 5:
            raise ValueError("max_active_jobs_per_user must not exceed 5.")
        if self.max_upload_files > 1000:
            raise ValueError("max_upload_files must not exceed 1000.")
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

    @classmethod
    def from_env(cls) -> Settings:
        """Build settings from environment variables."""
        return cls(
            data_dir=Path(os.getenv("DATA_DIR", "./data")).expanduser(),
            lrclib_app_id=os.getenv("LRCLIB_APP_ID", "").strip() or None,
            lrclib_api_key=os.getenv("LRCLIB_API_KEY", "").strip() or None,
            user_agent=os.getenv(
                "AUTOLYRICS_USER_AGENT",
                "AutoLyrics/2.4.0 (https://github.com/GenesysJ/AutoLyrics)",
            ),
            enable_lyrics_ovh=_get_bool("ENABLE_LYRICS_OVH", True),
            enable_lyricsdb=_get_bool("ENABLE_LYRICSDB", True),
            max_upload_bytes=_get_int("MAX_UPLOAD_BYTES", 2 * 1024**3),
            max_extracted_bytes=_get_int("MAX_EXTRACTED_BYTES", 5 * 1024**3),
            max_archive_files=_get_int("MAX_ARCHIVE_FILES", 10_000),
            max_upload_files=_get_int("MAX_UPLOAD_FILES", 1_000),
            http_timeout_seconds=_get_float("HTTP_TIMEOUT_SECONDS", 12.0),
            provider_delay_seconds=_get_float("PROVIDER_DELAY_SECONDS", 0.75),
            enable_musicbrainz=_get_bool("ENABLE_MUSICBRAINZ", True),
            musicbrainz_delay_seconds=_get_float("MUSICBRAINZ_DELAY_SECONDS", 1.05),
            job_retention_days=_get_int("JOB_RETENTION_DAYS", 10),
            max_stored_jobs_per_user=_get_int("MAX_STORED_JOBS_PER_USER", 100),
            session_lifetime_days=_get_int("SESSION_LIFETIME_DAYS", 7),
            allow_registration=_get_bool("ALLOW_REGISTRATION", True),
            cookie_secure=_get_bool("COOKIE_SECURE", True),
            max_concurrent_jobs=_get_int("MAX_CONCURRENT_JOBS", 2),
            max_active_jobs_per_user=_get_int("MAX_ACTIVE_JOBS_PER_USER", 2),
            max_pending_jobs=_get_int("MAX_PENDING_JOBS", 4),
            max_concurrent_uploads=_get_int("MAX_CONCURRENT_UPLOADS", 2),
            max_concurrent_uploads_per_user=_get_int("MAX_CONCURRENT_UPLOADS_PER_USER", 1),
            max_user_storage_bytes=_get_int("MAX_USER_STORAGE_BYTES", 20 * 1024**3),
            max_total_storage_bytes=_get_int("MAX_TOTAL_STORAGE_BYTES", 100 * 1024**3),
        )


settings = Settings.from_env()
