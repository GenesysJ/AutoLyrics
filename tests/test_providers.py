from pathlib import Path

import httpx

from autolyrics.config import Settings
from autolyrics.models import TrackMetadata
from autolyrics.providers.lrclib import LrclibProvider
from autolyrics.providers.lyrics_ovh import LyricsOvhProvider


def test_lrclib_search_parses_lyrics_record(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/api/get":
            return httpx.Response(404, json={"message": "not found"})
        if request.url.path == "/api/search":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 123,
                        "trackName": "Blinding Lights",
                        "artistName": "The Weeknd",
                        "albumName": "After Hours",
                        "duration": 200,
                        "instrumental": False,
                        "plainLyrics": "Plain lyrics",
                        "syncedLyrics": "[00:01.00]Synced lyrics",
                    }
                ],
            )
        return httpx.Response(404)

    client = httpx.Client(
        base_url="https://lrclib.net",
        transport=httpx.MockTransport(handler),
    )
    provider = LrclibProvider(_settings(tmp_path), client=client)
    track = TrackMetadata(
        Path("track.mp3"), "Blinding Lights (Extended Mix)", "The Weeknd", "After Hours", 200
    )
    result = provider.find(track)

    assert result is not None
    assert result.source == "LRCLIB"
    assert result.plain_lyrics == "Plain lyrics"
    assert result.synced_lyrics == "[00:01.00]Synced lyrics"
    assert calls == ["/api/get", "/api/search", "/api/search", "/api/search"]
    client.close()


def test_lyrics_ovh_checks_deezer_suggestion_before_fetch(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.startswith("/suggest/"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "title": "Blinding Lights",
                            "artist": {"name": "The Weeknd"},
                            "album": {"title": "After Hours"},
                            "duration": 200,
                        }
                    ]
                },
            )
        if request.url.raw_path == b"/v1/The%20Weeknd/Blinding%20Lights":
            return httpx.Response(200, json={"lyrics": "Plain fallback lyrics"})
        return httpx.Response(404)

    client = httpx.Client(
        base_url="https://api.lyrics.ovh",
        transport=httpx.MockTransport(handler),
    )
    provider = LyricsOvhProvider(_settings(tmp_path), client=client)
    track = TrackMetadata(Path("track.mp3"), "Blinding Lights", "The Weeknd", "After Hours", 200)
    result = provider.find(track)

    assert result is not None
    assert result.source == "Lyrics.ovh"
    assert result.plain_lyrics == "Plain fallback lyrics"
    assert len(calls) == 2
    client.close()


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path,
        lrclib_app_id=None,
        lrclib_api_key=None,
        user_agent="AutoLyricsTest/1.0 (https://example.test)",
        enable_lyrics_ovh=True,
        enable_lyricsdb=True,
        max_upload_bytes=100_000,
        max_extracted_bytes=100_000,
        max_archive_files=100,
        max_upload_files=100,
        http_timeout_seconds=1.0,
        provider_delay_seconds=0.0,
        enable_musicbrainz=True,
        musicbrainz_delay_seconds=1.0,
    )


def test_lyrics_ovh_retries_the_original_title_variant(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.startswith("/suggest/"):
            if len(calls) == 1:
                return httpx.Response(200, json={"data": []})
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "title": "Blinding Lights",
                            "artist": {"name": "The Weeknd"},
                            "album": {"title": "After Hours"},
                            "duration": 200,
                        }
                    ]
                },
            )
        if request.url.raw_path == b"/v1/The%20Weeknd/Blinding%20Lights":
            return httpx.Response(200, json={"lyrics": "Fallback lyrics"})
        return httpx.Response(404)

    client = httpx.Client(
        base_url="https://api.lyrics.ovh",
        transport=httpx.MockTransport(handler),
    )
    provider = LyricsOvhProvider(_settings(tmp_path), client=client)
    track = TrackMetadata(
        Path("track.mp3"),
        "Blinding Lights (Extended Mix)",
        "The Weeknd",
        "After Hours",
        200,
    )
    result = provider.find(track)

    assert result is not None
    assert result.plain_lyrics == "Fallback lyrics"
    assert len(calls) == 3
    client.close()


def test_lrclib_retries_service_unavailable_and_honors_retry_after(
    tmp_path: Path,
    monkeypatch,
) -> None:
    calls = 0
    waits: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, headers={"Retry-After": "2"})
        return httpx.Response(200, json={"ok": True})

    def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr("autolyrics.providers.lrclib.time.sleep", fake_sleep)
    client = httpx.Client(
        base_url="https://lrclib.net",
        transport=httpx.MockTransport(handler),
    )
    provider = LrclibProvider(_settings(tmp_path), client=client)

    result = provider._get_json("/api/search", {"track_name": "Test"})

    assert result == {"ok": True}
    assert calls == 2
    assert waits and waits[0] >= 2.0
    client.close()


def test_lyricsdb_fuzzy_endpoint_requires_provider_match_score(tmp_path: Path) -> None:
    from autolyrics.providers.lyricsdb import LyricsDbProvider

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/lyrics/fuzzy"
        assert request.url.params["title"] == "Example Song"
        assert request.url.params["artist"] == "Example Artist"
        return httpx.Response(
            200,
            text="[00:01.00]First line\n[00:02.00]Second line",
            headers={"X-Match-Score": "0.94"},
        )

    client = httpx.Client(
        base_url="https://lyricsdb.kollod.dev/api",
        transport=httpx.MockTransport(handler),
    )
    provider = LyricsDbProvider(_settings(tmp_path), client=client)
    track = TrackMetadata(Path("track.mp3"), "Example Song", "Example Artist", "Album", 120)

    candidate = provider.find(track)

    assert candidate is not None
    assert candidate.source == "LyricsDB"
    assert candidate.provider_confidence == 94.0
    assert candidate.synced_lyrics is not None
    client.close()


def test_lyricsdb_rejects_response_without_match_score(tmp_path: Path) -> None:
    from autolyrics.providers.lyricsdb import LyricsDbProvider

    client = httpx.Client(
        base_url="https://lyricsdb.kollod.dev/api",
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(200, text="[00:01.00]Possibly wrong lyrics")
        ),
    )
    provider = LyricsDbProvider(_settings(tmp_path), client=client)
    track = TrackMetadata(Path("track.mp3"), "Example Song", "Example Artist", "", 120)

    assert provider.find(track) is None
    client.close()


def test_lyrics_ovh_can_search_without_artist_when_album_and_duration_confirm_match(
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.startswith("/suggest/"):
            assert request.url.raw_path == b"/suggest/Blinding%20Lights"
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "title": "Blinding Lights",
                            "artist": {"name": "The Weeknd"},
                            "album": {"title": "After Hours"},
                            "duration": 200,
                        }
                    ]
                },
            )
        if request.url.raw_path == b"/v1/The%20Weeknd/Blinding%20Lights":
            return httpx.Response(200, json={"lyrics": "Recovered lyrics"})
        return httpx.Response(404)

    client = httpx.Client(
        base_url="https://api.lyrics.ovh",
        transport=httpx.MockTransport(handler),
    )
    provider = LyricsOvhProvider(_settings(tmp_path), client=client)
    track = TrackMetadata(Path("track.mp3"), "Blinding Lights", "", "After Hours", 200)

    result = provider.find(track)

    assert result is not None
    assert result.artist == "The Weeknd"
    assert result.plain_lyrics == "Recovered lyrics"
    assert len(calls) == 2
    client.close()
