"""Provider interfaces."""

from __future__ import annotations

from typing import Protocol

from lyric_batcher.models import LyricsCandidate, TrackMetadata


class LyricsProvider(Protocol):
    """A provider that can look up lyrics for a tagged audio track."""

    name: str

    def find(self, track: TrackMetadata) -> LyricsCandidate | None:
        """Find one plausible candidate. Matching is validated by the caller."""

    def close(self) -> None:
        """Release provider resources such as HTTP connection pools."""
