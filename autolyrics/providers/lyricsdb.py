"""LyricsDB public API provider for a broad, no-key fuzzy lyrics lookup."""

from __future__ import annotations

import logging
import math
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from autolyrics.config import Settings
from autolyrics.models import LyricsCandidate, TrackMetadata
from autolyrics.normalization import clean_artist, clean_title

LOGGER = logging.getLogger(__name__)


class LyricsDbProvider:
    """Use LyricsDB's documented fuzzy endpoint and its returned match score."""

    name = "LyricsDB"
    base_url = "https://lyricsdb.kollod.dev/api"

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.client = client or httpx.Client(
            base_url=self.base_url,
            headers={
                "User-Agent": settings.user_agent,
                "Accept": "text/plain",
            },
            timeout=max(30.0, settings.http_timeout_seconds),
            follow_redirects=True,
        )
        self._owns_client = client is None

    def close(self) -> None:
        """Close an internally created HTTP client."""
        if self._owns_client:
            self.client.close()

    def find(self, track: TrackMetadata) -> LyricsCandidate | None:
        """Return a line-synchronized LRC result only when the API confirms its score."""
        title = clean_title(track.title)
        artist = clean_artist(track.artist)
        if not title:
            return None

        params: dict[str, Any] = {"title": title, "format": "lrc"}
        if artist:
            params["artist"] = artist
        if track.album:
            params["album"] = track.album
        if track.duration and track.duration > 0:
            params["duration"] = round(track.duration, 2)

        try:
            response = self.client.get("/lyrics/fuzzy", params=params)
            if response.status_code == 429:
                wait = _retry_after_seconds(response.headers.get("Retry-After", "10"))
                LOGGER.warning("LyricsDB rate limited this client; retrying in %.1f seconds", wait)
                time.sleep(wait)
                response = self.client.get("/lyrics/fuzzy", params=params)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            lyrics = response.text.strip()
            raw_score = response.headers.get("X-Match-Score")
            if not lyrics or raw_score is None:
                LOGGER.info(
                    "LyricsDB response for %s did not contain lyrics or a match score",
                    title,
                )
                return None
            provider_confidence = float(raw_score)
            if not math.isfinite(provider_confidence):
                return None
            if provider_confidence <= 1.0:
                provider_confidence *= 100.0
            provider_confidence = min(100.0, max(0.0, provider_confidence))
            if provider_confidence <= 0.0:
                return None
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            LOGGER.info("LyricsDB lookup failed for %s: %s", title, exc)
            return None

        return LyricsCandidate(
            title=track.title,
            artist=track.artist,
            album=track.album,
            duration=track.duration,
            plain_lyrics=None,
            synced_lyrics=lyrics,
            instrumental=False,
            source=self.name,
            source_url="https://lyricsdb.kollod.dev/",
            provider_confidence=provider_confidence,
        )


def _retry_after_seconds(value: str) -> float:
    """Parse Retry-After values as seconds or HTTP dates."""
    try:
        delay = float(value)
        return max(1.0, delay) if math.isfinite(delay) else 10.0
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=UTC)
            return max(1.0, (retry_at - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return 10.0
