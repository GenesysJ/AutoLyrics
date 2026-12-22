"""Lyrics.ovh fallback, verifying Deezer suggestions before requesting lyrics."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import httpx

from autolyrics.config import Settings
from autolyrics.models import LyricsCandidate, TrackMetadata
from autolyrics.normalization import best_match, clean_artist, search_title_variants

LOGGER = logging.getLogger(__name__)


class LyricsOvhProvider:
    """Use lyrics.ovh's no-key suggestion and lyrics endpoints as a fallback."""

    name = "Lyrics.ovh"
    base_url = "https://api.lyrics.ovh"

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        headers = {"User-Agent": settings.user_agent, "Accept": "application/json"}
        self.client = client or httpx.Client(
            base_url=self.base_url,
            headers=headers,
            timeout=settings.http_timeout_seconds,
            follow_redirects=True,
        )
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def find(self, track: TrackMetadata) -> LyricsCandidate | None:
        artist_query = clean_artist(track.artist)
        title_variants = search_title_variants(track.title)
        if not title_variants:
            return None

        candidates: list[LyricsCandidate] = []
        seen_candidates: set[tuple[str, str, str, float | None]] = set()
        for title_query in title_variants[:2]:
            try:
                search_query = " ".join(part for part in (artist_query, title_query) if part)
                suggestion_response = self.client.get(
                    f"/suggest/{quote(search_query, safe='')}"
                )
                if suggestion_response.status_code == 404:
                    continue
                suggestion_response.raise_for_status()
                suggestions = _extract_suggestions(suggestion_response.json())
            except (httpx.HTTPError, ValueError, TypeError) as exc:
                LOGGER.info("Lyrics.ovh suggestions unavailable: %s", exc)
                continue

            for item in suggestions:
                candidate = _parse_suggestion(item)
                if candidate is None:
                    continue
                key = (
                    candidate.artist.casefold(),
                    candidate.title.casefold(),
                    candidate.album.casefold(),
                    candidate.duration,
                )
                if key not in seen_candidates:
                    seen_candidates.add(key)
                    candidates.append(candidate)

        match = best_match(track, candidates)
        if match is None or match.score < 90.0:
            return None

        candidate = match.candidate
        try:
            response = self.client.get(
                "/v1/{}/{}".format(
                    quote(candidate.artist, safe=""),
                    quote(candidate.title, safe=""),
                )
            )
            if response.status_code == 404:
                return None
            response.raise_for_status()
            payload = response.json()
            lyrics = payload.get("lyrics") if isinstance(payload, dict) else None
            if not isinstance(lyrics, str) or not lyrics.strip():
                return None
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            LOGGER.info("Lyrics.ovh lyrics request failed: %s", exc)
            return None

        return LyricsCandidate(
            title=candidate.title,
            artist=candidate.artist,
            album=candidate.album,
            duration=candidate.duration,
            plain_lyrics=lyrics.strip(),
            synced_lyrics=None,
            instrumental=False,
            source=self.name,
            source_url="https://api.lyrics.ovh",
        )


def _extract_suggestions(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    tracks = payload.get("tracks")
    if isinstance(tracks, dict) and isinstance(tracks.get("data"), list):
        return [item for item in tracks["data"] if isinstance(item, dict)]
    return []


def _parse_suggestion(item: dict[str, Any]) -> LyricsCandidate | None:
    title = str(item.get("title") or item.get("title_short") or "").strip()
    artist_item = item.get("artist")
    artist = str(artist_item.get("name") or "").strip() if isinstance(artist_item, dict) else ""
    album_item = item.get("album")
    album = str(album_item.get("title") or "").strip() if isinstance(album_item, dict) else ""
    if not title or not artist:
        return None
    return LyricsCandidate(
        title=title,
        artist=artist,
        album=album,
        duration=_as_float(item.get("duration")),
        plain_lyrics=None,
        synced_lyrics=None,
        instrumental=False,
        source="Lyrics.ovh",
    )


def _as_float(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None
