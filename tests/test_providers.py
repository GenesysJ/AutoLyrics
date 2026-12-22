from pathlib import Path

import httpx

from lyric_batcher.config import Settings
from lyric_batcher.models import TrackMetadata
from lyric_batcher.providers.lrclib import LrclibProvider
from lyric_batcher.providers.lyrics_ovh import LyricsOvhProvider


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
    assert calls == ["/api/get", "/api/search", "/api/search"]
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
        user_agent="LyricBatcherTest/1.0 (https://example.test)",
        enable_lyrics_ovh=True,
        max_upload_bytes=100_000,
        max_extracted_bytes=100_000,
        max_archive_files=100,
        max_upload_files=100,
        http_timeout_seconds=1.0,
        provider_delay_seconds=0.0,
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

    monkeypatch.setattr("lyric_batcher.providers.lrclib.time.sleep", fake_sleep)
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
