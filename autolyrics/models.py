"""Typed domain models shared by providers and processing services."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


@dataclass(frozen=True, slots=True)
class TrackMetadata:
    """Metadata extracted from an audio file or enriched from a catalog."""

    path: Path
    title: str
    artist: str
    album: str
    duration: float | None
    isrc: str = ""
    album_artist: str = ""
    composer: str = ""
    date: str = ""
    genre: str = ""
    track_number: str = ""
    movie_title: str = ""
    musicbrainz_id: str = ""
    metadata_source: str = "file tags"


@dataclass(frozen=True, slots=True)
class LyricsCandidate:
    """A result returned by a lyrics provider."""

    title: str
    artist: str
    album: str
    duration: float | None
    plain_lyrics: str | None
    synced_lyrics: str | None
    instrumental: bool
    source: str
    source_url: str | None = None
    provider_confidence: float | None = None


@dataclass(frozen=True, slots=True)
class MatchResult:
    """A candidate together with its local fuzzy-match confidence."""

    candidate: LyricsCandidate
    score: float


@dataclass(frozen=True, slots=True)
class ProcessingOptions:
    """Per-job choices supplied by the user."""

    overwrite: bool = False
    prefer_synced: bool = True
    min_confidence: float = 86.0
    skip_duplicates: bool = True
    enrich_metadata: bool = True
    deep_metadata: bool = False
    normalize_existing_lyrics: bool = True


@dataclass(slots=True)
class FileResult:
    """Public processing result for one discovered audio file."""

    filename: str
    status: Literal[
        "lyrics_added",
        "lyrics_added_synced",
        "already_has_lyrics",
        "instrumental",
        "not_found",
        "low_confidence",
        "duplicate",
        "unsupported",
        "error",
    ]
    message: str
    source: str | None = None
    confidence: float | None = None
    matched_title: str | None = None
    matched_artist: str | None = None
    matched_album: str | None = None
    composer: str | None = None
    movie_title: str | None = None
    metadata_source: str | None = None
    verified_tag: str | None = None
    verification_passed: bool | None = None


@dataclass(slots=True)
class ProcessingSummary:
    """Aggregate counters and per-file outcomes."""

    total_audio_files: int = 0
    processed_files: int = 0
    added: int = 0
    skipped: int = 0
    not_found: int = 0
    duplicates: int = 0
    errors: int = 0
    results: list[FileResult] = field(default_factory=list)
