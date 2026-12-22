"""Metadata enrichment through the free MusicBrainz Web Service."""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote

import httpx

from autolyrics.config import Settings
from autolyrics.models import LyricsCandidate, TrackMetadata
from autolyrics.normalization import normalize_text, score_candidate

LOGGER = logging.getLogger(__name__)
_REQUEST_LOCK = threading.Lock()
_LAST_REQUEST_AT = 0.0
_SOUNDTRACK_MARKERS = (
    "original motion picture soundtrack",
    "motion picture soundtrack",
    "original soundtrack",
    "soundtrack",
    "bande originale",
    "b.o.f.",
)


class MusicBrainzEnricher:
    """Fill missing artist, album and soundtrack credits without replacing user tags."""

    base_url = "https://musicbrainz.org/ws/2"

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self.client = client or httpx.Client(
            base_url=self.base_url,
            headers={
                "User-Agent": settings.user_agent,
                "Accept": "application/json",
            },
            timeout=settings.http_timeout_seconds,
            follow_redirects=True,
        )
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def enrich(self, track: TrackMetadata) -> TrackMetadata:
        """Return a metadata copy with only absent fields populated from MusicBrainz."""
        if not self.settings.enable_musicbrainz:
            return track
        if (
            track.title
            and track.artist
            and track.album
            and track.isrc
            and track.composer
            and track.movie_title
        ):
            return track

        try:
            payload = self._lookup(track)
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            LOGGER.info("MusicBrainz metadata lookup failed for %s: %s", track.path.name, exc)
            return track
        if not isinstance(payload, dict):
            return track

        recording = self._select_recording(track, payload)
        if recording is None:
            return track
        title = _text(recording.get("title"))
        artist = _artist_credit(recording.get("artist-credit") or recording.get("artist_credit"))
        release = _best_release(recording.get("release-list") or recording.get("releases"))
        album = _text(release.get("title")) if release else ""
        release_group = release.get("release-group") or release.get("release_group") or {}
        album_artist = _artist_credit(
            release.get("artist-credit") or release.get("artist_credit")
        )
        release_date = _text(release.get("date")) or _text(
            release_group.get("first-release-date") or release_group.get("first_release_date")
        )
        genre = _text(recording.get("genres") or release.get("genres"))
        composer = _credit_names(
            recording.get("relation-list") or recording.get("relations")
        )
        movie_title = _movie_title(release)
        duration_value = recording.get("length")
        try:
            duration = float(duration_value) / 1000 if duration_value is not None else None
        except (TypeError, ValueError):
            duration = None

        enriched = replace(
            track,
            title=track.title or title,
            artist=track.artist or artist,
            album=track.album or album,
            album_artist=track.album_artist or album_artist or artist,
            date=track.date or release_date,
            genre=track.genre or genre,
            duration=track.duration or duration,
            composer=track.composer or composer,
            movie_title=track.movie_title or movie_title,
            musicbrainz_id=track.musicbrainz_id or _text(recording.get("id")),
            metadata_source="MusicBrainz" if any(
                [title, artist, album, composer, movie_title]
            ) else track.metadata_source,
        )
        return enriched

    def _lookup(self, track: TrackMetadata) -> Any:
        if track.isrc:
            isrc_payload = self._get(
                f"/isrc/{quote(track.isrc, safe='')}",
                {
                    "fmt": "json",
                    "inc": "artist-credits+releases+recording-rels+work-rels",
                },
            )
            if _recordings_from_payload(isrc_payload):
                return isrc_payload

        query_parts = [f'recording:"{_lucene_escape(track.title)}"']
        if track.artist:
            query_parts.append(f'artist:"{_lucene_escape(track.artist)}"')
        params = {
            "query": " AND ".join(query_parts),
            "fmt": "json",
            "limit": 8,
            "inc": "artist-credits+releases+recording-rels+work-rels",
        }
        payload = self._get("/recording", params)
        if _recordings_from_payload(payload):
            return payload

        # Second, typo-tolerant pass: MusicBrainz' Lucene index supports fuzzy terms.
        title_terms = [f'{term}~1' for term in normalize_text(track.title).split() if term]
        fuzzy_query = " AND ".join(f'recording:{term}' for term in title_terms)
        artist_terms = [f'{term}~1' for term in normalize_text(track.artist).split() if term]
        if artist_terms:
            fuzzy_query += " AND " + " AND ".join(f'artist:{term}' for term in artist_terms)
        if not fuzzy_query:
            return payload
        return self._get(
            "/recording",
            {
                "query": fuzzy_query,
                "fmt": "json",
                "limit": 8,
                "inc": "artist-credits+releases+recording-rels+work-rels",
            },
        )

    def _get(self, path: str, params: dict[str, Any]) -> Any:
        """Send a rate-limited request and honor temporary upstream throttling."""
        global _LAST_REQUEST_AT
        with _REQUEST_LOCK:
            for attempt in range(3):
                elapsed = time.monotonic() - _LAST_REQUEST_AT
                delay = self.settings.musicbrainz_delay_seconds
                if elapsed < delay:
                    time.sleep(delay - elapsed)

                response = self.client.get(path, params=params)
                _LAST_REQUEST_AT = time.monotonic()
                if response.status_code not in {429, 503}:
                    break
                if attempt == 2:
                    response.raise_for_status()
                wait_seconds = _retry_after_seconds(
                    response.headers.get("Retry-After", "1")
                )
                LOGGER.warning(
                    "MusicBrainz returned HTTP %s; retrying in %.1f seconds",
                    response.status_code,
                    wait_seconds,
                )
                time.sleep(wait_seconds)

        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    @staticmethod
    def _select_recording(track: TrackMetadata, payload: dict[str, Any]) -> dict[str, Any] | None:
        recordings = _recordings_from_payload(payload)
        if not isinstance(recordings, list):
            if payload.get("title"):
                return payload
            return None
        candidates: list[tuple[float, dict[str, Any]]] = []
        for recording in recordings:
            if not isinstance(recording, dict):
                continue
            releases = recording.get("release-list") or recording.get("releases")
            best_release = _best_release(releases)
            candidate = LyricsCandidate(
                title=_text(recording.get("title")),
                artist=_artist_credit(
                    recording.get("artist-credit") or recording.get("artist_credit")
                ),
                album=_text(best_release.get("title")),
                duration=_milliseconds_to_seconds(recording.get("length")),
                plain_lyrics=None,
                synced_lyrics=None,
                instrumental=False,
                source="MusicBrainz",
            )
            score = score_candidate(track, candidate)
            candidates.append((score, recording))
        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0], reverse=True)
        best_score, best_recording = candidates[0]
        if track.artist:
            return best_recording if best_score >= 82.0 else None

        # Without an artist, do not accept title-only ambiguity. Require an exact-ish
        # title and independent album/duration confirmation before writing new tags.
        best_release = _best_release(
            best_recording.get("release-list") or best_recording.get("releases")
        )
        title_score = _similarity(track.title, _text(best_recording.get("title")))
        album_score = _similarity(track.album, _text(best_release.get("title")))
        duration_score = _duration_similarity(
            track.duration, _milliseconds_to_seconds(best_recording.get("length"))
        )
        confirmed = title_score >= 97.0 and (
            (album_score >= 90.0 and duration_score >= 85.0)
            or (not track.album and duration_score >= 96.0)
        )
        return best_recording if confirmed else None


def _recordings_from_payload(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    recordings = payload.get("recording-list") or payload.get("recordings")
    if not isinstance(recordings, list):
        return []
    return [item for item in recordings if isinstance(item, dict)]


def _similarity(left: str, right: str) -> float:
    from rapidfuzz import fuzz

    if not left or not right:
        return 0.0
    return float(fuzz.ratio(normalize_text(left), normalize_text(right)))


def _duration_similarity(left: float | None, right: float | None) -> float:
    if left is None or right is None or left <= 0 or right <= 0:
        return 0.0
    return max(0.0, 100.0 - abs(left - right) / max(5.0, left * 0.04) * 100.0)


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(text for item in value if (text := _text(item)))
    if isinstance(value, dict):
        return _text(value.get("name") or value.get("title"))
    return str(value).strip()


def _artist_credit(value: Any) -> str:
    if not isinstance(value, list):
        return ""
    names: list[str] = []
    for item in value:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict):
            name = _text(item.get("name")) or _text(item.get("artist"))
            if name:
                names.append(name)
            join_phrase = _text(item.get("joinphrase"))
            if join_phrase and names:
                names[-1] = names[-1] + join_phrase
    return "".join(names).strip()


def _best_release(value: Any) -> dict[str, Any]:
    if not isinstance(value, list):
        return {}
    releases = [item for item in value if isinstance(item, dict)]
    soundtrack = next((item for item in releases if _is_soundtrack_release(item)), None)
    return soundtrack or (releases[0] if releases else {})


def _is_soundtrack_release(release: dict[str, Any]) -> bool:
    release_group = release.get("release-group") or release.get("release_group") or {}
    secondary_types = (
        release_group.get("secondary-type-list")
        or release_group.get("secondary-types")
        or []
    )
    labels: set[str] = set()
    for item in secondary_types:
        if isinstance(item, dict):
            value = item.get("name") or item.get("type") or item.get("value")
        else:
            value = item
        label = _text(value).casefold()
        if label:
            labels.add(label)
    title = _text(release.get("title")).casefold()
    return "soundtrack" in labels or any(marker in title for marker in _SOUNDTRACK_MARKERS)


def _movie_title(release: dict[str, Any]) -> str:
    if not release or not _is_soundtrack_release(release):
        return ""
    title = _text(release.get("title"))
    suffix_patterns = (
        r"\s*[\[(]\s*(?:(?:original\s+)?(?:motion\s+picture\s+)?soundtrack|"
        r"bande\s+originale(?:\s+du\s+film)?|b\.o\.f\.?)[^)]*[)\]]\s*$",
        r"\s*[-–—:]?\s*(?:original\s+)?(?:motion\s+picture\s+)?soundtrack.*$",
        r"\s*[-–—:]?\s*(?:bande\s+originale(?:\s+du\s+film)?|b\.o\.f\.?).*$",
    )
    for pattern in suffix_patterns:
        title = re.sub(pattern, "", title, flags=re.IGNORECASE).strip()
    return title.strip(" -–—:()[]")


def _credit_names(value: Any) -> str:
    if not isinstance(value, list):
        return ""
    allowed = {"composer", "lyricist", "writer", "writer/composer", "composer/lyricist"}
    names: list[str] = []
    for relation in value:
        if not isinstance(relation, dict):
            continue
        relationship_type = _text(relation.get("type")).casefold()
        if relationship_type not in allowed:
            continue
        target = relation.get("artist") or relation.get("work") or relation.get("target")
        name = _text(target)
        if name and name not in names:
            names.append(name)
    return "; ".join(names)


def _milliseconds_to_seconds(value: Any) -> float | None:
    try:
        return None if value is None else float(value) / 1000
    except (TypeError, ValueError):
        return None


def _retry_after_seconds(value: str) -> float:
    """Parse Retry-After as either a delay in seconds or an HTTP date."""
    try:
        delay = float(value)
        return max(1.0, delay) if delay >= 0 else 1.0
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=UTC)
            return max(1.0, (retry_at - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return 1.0


def _lucene_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')
