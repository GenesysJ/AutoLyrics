"""LRCLIB provider using its documented free JSON API."""

from __future__ import annotations

import logging
import math
import random
import threading
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from autolyrics.config import Settings
from autolyrics.models import LyricsCandidate, TrackMetadata
from autolyrics.normalization import clean_artist, search_title_variants

LOGGER = logging.getLogger(__name__)
_REQUEST_LOCK = threading.Lock()
_LAST_REQUEST_AT = 0.0


class LrclibProvider:
    """Search LRCLIB while identifying the client and respecting its rate limits."""

    name = "LRCLIB"
    base_url = "https://lrclib.net"

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        headers = {"User-Agent": settings.user_agent, "Accept": "application/json"}
        if settings.lrclib_app_id:
            headers["Lrclib-App-Id"] = settings.lrclib_app_id
        if settings.lrclib_api_key:
            headers["Lrclib-Api-Key"] = settings.lrclib_api_key
        self.client = client or httpx.Client(
            base_url=self.base_url,
            headers=headers,
            timeout=settings.http_timeout_seconds,
            follow_redirects=True,
        )
        self._owns_client = client is None

    def close(self) -> None:
        """Close an internally created HTTP client."""
        if self._owns_client:
            self.client.close()

    def _get_json(self, path: str, params: dict[str, Any]) -> Any:
        global _LAST_REQUEST_AT
        # All jobs in this process share one limiter because LRCLIB also limits by IP.
        with _REQUEST_LOCK:
            for attempt in range(3):
                elapsed = time.monotonic() - _LAST_REQUEST_AT
                delay = self.settings.provider_delay_seconds
                if elapsed < delay:
                    time.sleep(delay - elapsed)

                response = self.client.get(path, params=params)
                _LAST_REQUEST_AT = time.monotonic()
                if response.status_code in {429, 503}:
                    retry_after = response.headers.get("Retry-After", "1")
                    wait_seconds = _retry_after_seconds(retry_after)
                    if attempt == 2:
                        response.raise_for_status()
                    jitter = random.uniform(0.0, wait_seconds * 0.3)
                    total_wait = wait_seconds + jitter
                    LOGGER.warning(
                        "LRCLIB returned HTTP %s; retrying in %.1f seconds",
                        response.status_code,
                        total_wait,
                    )
                    time.sleep(total_wait)
                    continue
                if response.status_code == 404:
                    return None
                response.raise_for_status()
                return response.json()
        return None

    @staticmethod
    def _parse_record(record: dict[str, Any]) -> LyricsCandidate | None:
        title = str(record.get("trackName") or record.get("name") or "").strip()
        artist = str(record.get("artistName") or "").strip()
        if not title:
            return None
        return LyricsCandidate(
            title=title,
            artist=artist,
            album=str(record.get("albumName") or "").strip(),
            duration=_as_float(record.get("duration")),
            plain_lyrics=_optional_text(record.get("plainLyrics")),
            synced_lyrics=_optional_text(record.get("syncedLyrics")),
            instrumental=bool(record.get("instrumental", False)),
            source="LRCLIB",
            source_url=f"https://lrclib.net/api/get/{record['id']}" if record.get("id") else None,
        )

    def find(self, track: TrackMetadata) -> LyricsCandidate | None:
        """Try the exact track signature, then broader catalog searches."""
        artist = clean_artist(track.artist)
        variants = search_title_variants(track.title)

        if artist and variants and track.duration:
            exact_params: dict[str, Any] = {
                "track_name": variants[0],
                "artist_name": artist,
                "duration": round(track.duration),
            }
            if track.album:
                exact_params["album_name"] = track.album
            exact_record = self._get_json("/api/get", exact_params)
            if isinstance(exact_record, dict):
                candidate = self._parse_record(exact_record)
                if candidate is not None and _candidate_has_text(candidate):
                    return candidate

        collected: list[dict[str, Any]] = []
        search_attempts: list[dict[str, Any]] = []
        if variants:
            primary = {"track_name": variants[0]}
            if artist:
                primary["artist_name"] = artist
            if track.album:
                primary["album_name"] = track.album
            search_attempts.append(primary)
            if len(variants) > 1 and normalize_query(variants[1]) != normalize_query(variants[0]):
                relaxed: dict[str, Any] = {"track_name": variants[1]}
                if artist:
                    relaxed["artist_name"] = artist
                search_attempts.append(relaxed)
            if artist:
                search_attempts.append({"q": f"{variants[0]} {artist}"})

        for params in search_attempts:
            payload = self._get_json("/api/search", params)
            if isinstance(payload, list):
                collected.extend(item for item in payload if isinstance(item, dict))

        candidates: list[LyricsCandidate] = []
        seen_ids: set[str] = set()
        for record in collected:
            record_id = str(record.get("id", ""))
            if record_id and record_id in seen_ids:
                continue
            if record_id:
                seen_ids.add(record_id)
            candidate = self._parse_record(record)
            if candidate is not None and (candidate.instrumental or _candidate_has_text(candidate)):
                candidates.append(candidate)

        from autolyrics.normalization import best_match

        match = best_match(track, candidates)
        return None if match is None else match.candidate


def normalize_query(value: str) -> str:
    """Normalize query text for duplicate search-attempt suppression."""
    return " ".join(value.casefold().split())


def _candidate_has_text(candidate: LyricsCandidate) -> bool:
    return bool((candidate.plain_lyrics or "").strip() or (candidate.synced_lyrics or "").strip())


def _optional_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _as_float(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _retry_after_seconds(value: str) -> float:
    """Parse Retry-After as either delay seconds or an HTTP date."""
    try:
        delay = float(value)
        return max(1.0, delay) if math.isfinite(delay) else 2.0
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=UTC)
            return max(1.0, (retry_at - datetime.now(UTC)).total_seconds())
        except (AttributeError, TypeError, ValueError, OverflowError):
            return 2.0
