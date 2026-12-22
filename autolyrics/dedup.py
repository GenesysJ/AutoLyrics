"""Persistent duplicate detection for repeated audio uploads."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from autolyrics.models import TrackMetadata
from autolyrics.normalization import normalize_text


class DuplicateIndex:
    """Store completed track attempts in SQLite and detect future duplicates."""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._initialize()

    def reserve(
        self,
        path: Path,
        metadata: TrackMetadata,
        job_id: str,
        *,
        digest: str | None = None,
    ) -> tuple[str, bool, Path | None, str | None]:
        """Reserve a track and identify an exact or metadata-level previous copy."""
        digest = digest or hash_file(path)
        identity_key = metadata_identity_key(metadata)
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            duplicate = connection.execute(
                """SELECT processed_path FROM processed_tracks
                   WHERE sha256 = ? AND state IN ('done', 'pending') LIMIT 1""",
                (digest,),
            ).fetchone()
            match_kind = "sha256" if duplicate is not None else None
            if duplicate is None and metadata.isrc:
                duplicate = connection.execute(
                    """SELECT processed_path FROM processed_tracks
                       WHERE isrc = ? AND state IN ('done', 'pending') LIMIT 1""",
                    (metadata.isrc,),
                ).fetchone()
                match_kind = "isrc" if duplicate is not None else match_kind
            if duplicate is None and identity_key and metadata.duration is not None:
                duplicate = connection.execute(
                    """SELECT processed_path FROM processed_tracks
                       WHERE identity_key = ? AND state IN ('done', 'pending')
                         AND duration IS NOT NULL AND ABS(duration - ?) <= 2.5
                       LIMIT 1""",
                    (identity_key, metadata.duration),
                ).fetchone()
                match_kind = "metadata" if duplicate is not None else match_kind
            if duplicate is not None:
                connection.commit()
                previous = Path(duplicate[0]) if duplicate[0] else None
                return digest, True, previous, match_kind

            connection.execute(
                """INSERT OR REPLACE INTO processed_tracks
                   (
                       sha256, identity_key, isrc, title, artist, duration,
                       state, job_id, created_at, processed_path
                   )
                   VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)""",
                (
                    digest,
                    identity_key,
                    metadata.isrc,
                    metadata.title,
                    metadata.artist,
                    metadata.duration,
                    job_id,
                    datetime.now(UTC).isoformat(),
                    str(path.resolve()),
                ),
            )
            connection.commit()
        return digest, False, None, None

    def finish(self, digest: str, *, successful: bool, processed_path: Path | None = None) -> None:
        """Keep completed reservations for future duplicate checks; release technical failures."""
        with self._lock, self._connect() as connection:
            if successful:
                connection.execute(
                    """UPDATE processed_tracks SET state = 'done', processed_path = ?
                       WHERE sha256 = ?""",
                    (str(processed_path.resolve()) if processed_path else None, digest),
                )
            else:
                connection.execute(
                    "DELETE FROM processed_tracks WHERE sha256 = ? AND state = 'pending'",
                    (digest,),
                )
            connection.commit()

    def count(self) -> int:
        """Return the number of completed tracks currently indexed."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) FROM processed_tracks WHERE state = 'done'"
            ).fetchone()
            return int(row[0]) if row else 0

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS processed_tracks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    sha256 TEXT NOT NULL UNIQUE,
                    identity_key TEXT NOT NULL DEFAULT '',
                    isrc TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    artist TEXT NOT NULL,
                    duration REAL,
                    state TEXT NOT NULL,
                    job_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    processed_path TEXT
                )"""
            )
            columns = {row[1] for row in connection.execute("PRAGMA table_info(processed_tracks)")}
            if "processed_path" not in columns:
                connection.execute("ALTER TABLE processed_tracks ADD COLUMN processed_path TEXT")
            connection.execute(
                """CREATE INDEX IF NOT EXISTS idx_track_identity
                   ON processed_tracks(identity_key, state)"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_track_isrc ON processed_tracks(isrc, state)"
            )
            connection.commit()


def hash_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Hash file bytes incrementally so large audio files do not fill memory."""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def metadata_identity_key(metadata: TrackMetadata) -> str:
    """Build a stable identity from the normalized artist and base song title."""
    from autolyrics.normalization import clean_artist, clean_title

    artist = normalize_text(clean_artist(metadata.artist))
    title = normalize_text(clean_title(metadata.title))
    if not artist or not title:
        return ""
    return hashlib.sha256(f"{artist}\x1f{title}".encode("utf-8")).hexdigest()
