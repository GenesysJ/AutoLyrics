from pathlib import Path

import httpx

from autolyrics.config import Settings
from autolyrics.metadata.musicbrainz import (
    MusicBrainzEnricher,
    _is_soundtrack_release,
    _movie_title,
)
from autolyrics.models import TrackMetadata


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path,
        lrclib_app_id=None,
        lrclib_api_key=None,
        user_agent="AutoLyricsTest/1.0 (https://example.test)",
        enable_lyrics_ovh=False,
        enable_lyricsdb=False,
        max_upload_bytes=100_000,
        max_extracted_bytes=100_000,
        max_archive_files=100,
        max_upload_files=100,
        http_timeout_seconds=2.0,
        provider_delay_seconds=0.0,
        enable_musicbrainz=True,
        musicbrainz_delay_seconds=1.0,
    )


def test_movie_title_is_extracted_only_from_soundtrack_releases() -> None:
    soundtrack = {
        "title": "The Film (Original Motion Picture Soundtrack)",
        "release-group": {"secondary-types": [{"name": "soundtrack"}]},
    }
    album = {"title": "Ordinary Studio Album", "release-group": {"secondary-types": ["album"]}}

    assert _is_soundtrack_release(soundtrack)
    assert _movie_title(soundtrack) == "The Film"
    assert not _is_soundtrack_release(album)
    assert _movie_title(album) == ""


def test_french_bande_originale_suffix_is_removed() -> None:
    release = {
        "title": "Le Film (Bande originale du film)",
        "release-group": {"secondary-types": ["soundtrack"]},
    }
    assert _movie_title(release) == "Le Film"


def test_musicbrainz_enriches_missing_album_composer_and_movie_title(tmp_path, monkeypatch) -> None:
    payload = {
        "recordings": [
            {
                "id": "recording-mbid",
                "title": "Theme Song",
                "artist-credit": [{"name": "Film Composer", "joinphrase": ""}],
                "length": "180000",
                "relations": [
                    {"type": "composer", "artist": {"name": "A. Composer"}},
                    {"type": "lyricist", "artist": {"name": "B. Writer"}},
                ],
                "releases": [
                    {
                        "title": "The Film - Original Soundtrack",
                        "release-group": {"secondary-types": ["soundtrack"]},
                    }
                ],
            }
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/ws/2/recording"
        return httpx.Response(200, json=payload)

    client = httpx.Client(
        base_url="https://musicbrainz.org/ws/2",
        transport=httpx.MockTransport(handler),
    )
    enricher = MusicBrainzEnricher(_settings(tmp_path), client=client)
    monkeypatch.setattr("autolyrics.metadata.musicbrainz._LAST_REQUEST_AT", -100.0)
    track = TrackMetadata(
        path=Path("theme.mp3"),
        title="Theme Song",
        artist="Film Composer",
        album="",
        duration=180,
    )

    result = enricher.enrich(track)

    assert result.album == "The Film - Original Soundtrack"
    assert result.composer == "A. Composer; B. Writer"
    assert result.movie_title == "The Film"
    assert result.musicbrainz_id == "recording-mbid"
    client.close()


def test_musicbrainz_retries_rate_limit_and_honors_retry_after(
    tmp_path, monkeypatch
) -> None:
    calls = 0
    waits: list[float] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, headers={"Retry-After": "2"})
        return httpx.Response(200, json={"recordings": []})

    def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr("autolyrics.metadata.musicbrainz.time.sleep", fake_sleep)
    monkeypatch.setattr("autolyrics.metadata.musicbrainz._LAST_REQUEST_AT", -100.0)
    client = httpx.Client(
        base_url="https://musicbrainz.org/ws/2",
        transport=httpx.MockTransport(handler),
    )
    enricher = MusicBrainzEnricher(_settings(tmp_path), client=client)

    payload = enricher._get("/recording", {"query": "test"})

    assert payload == {"recordings": []}
    assert calls == 2
    assert waits and waits[0] >= 2.0
    client.close()
