from pathlib import Path

from autolyrics.models import LyricsCandidate, TrackMetadata
from autolyrics.normalization import (
    clean_artist,
    clean_title,
    normalize_text,
    score_candidate,
    search_title_variants,
)


def test_removes_release_noise_without_changing_original_title() -> None:
    assert clean_title("Midnight City (Extended Mix)") == "Midnight City"
    assert clean_title("Midnight City - Radio Edit") == "Midnight City"
    assert clean_title("Midnight City (Remastered 2021)") == "Midnight City"
    assert clean_title("Midnight City (feat. Guest Artist)") == "Midnight City"
    assert clean_title("Midnight City Extended Mix") == "Midnight City"
    assert clean_title("Midnight City - Extended Mix - Remaster 2021") == "Midnight City"


def test_preserves_meaningful_parenthetical_title() -> None:
    assert clean_title("Song (Live at Wembley)") == "Song (Live at Wembley)"


def test_normalizes_accents_and_punctuation() -> None:
    assert normalize_text("Beyoncé & Jay-Z") == "beyonce and jay z"


def test_featured_artist_is_removed_from_artist_query() -> None:
    assert clean_artist("Main Artist feat. Guest Artist") == "Main Artist"


def test_search_title_variants_are_deduplicated() -> None:
    assert search_title_variants("Midnight City (Extended Mix)") == [
        "Midnight City",
        "Midnight City (Extended Mix)",
    ]


def test_fuzzy_match_uses_artist_title_and_duration() -> None:
    track = TrackMetadata(
        path=Path("track.mp3"),
        title="Blinding Lights (Extended Mix)",
        artist="The Weeknd feat. Guest",
        album="After Hours",
        duration=200.0,
    )
    candidate = LyricsCandidate(
        title="Blinding Lights",
        artist="The Weeknd",
        album="After Hours",
        duration=201.0,
        plain_lyrics="Example lyrics",
        synced_lyrics=None,
        instrumental=False,
        source="test",
    )
    assert score_candidate(track, candidate) >= 98.0


def test_artist_mismatch_reduces_confidence() -> None:
    track = TrackMetadata(Path("track.mp3"), "Stay", "Artist One", "", 180.0)
    candidate = LyricsCandidate(
        "Stay", "Artist Two", "", 180.0, "Lyrics", None, False, "test"
    )
    assert score_candidate(track, candidate) < 90.0


def test_missing_artist_rejects_title_only_match_even_at_low_ui_threshold() -> None:
    track = TrackMetadata(Path("track.mp3"), "Home", "", "", None)
    candidate = LyricsCandidate("Home", "A Band", "", None, "Lyrics", None, False, "test")
    assert score_candidate(track, candidate) < 70.0


def test_missing_artist_can_match_when_album_and_duration_confirm_identity() -> None:
    track = TrackMetadata(Path("track.mp3"), "Home", "", "Great Album", 180.0)
    candidate = LyricsCandidate(
        "Home", "A Band", "Great Album", 180.0, "Lyrics", None, False, "test"
    )
    assert score_candidate(track, candidate) == 90.0


def test_missing_provider_artist_is_rejected_even_at_low_ui_threshold() -> None:
    track = TrackMetadata(Path("track.mp3"), "Home", "A Band", "", None)
    candidate = LyricsCandidate("Home", "", "", None, "Lyrics", None, False, "test")
    assert score_candidate(track, candidate) < 70.0


def test_provider_match_confidence_caps_local_match_score() -> None:
    track = TrackMetadata(Path("track.mp3"), "Example Song", "Example Artist", "Album", 180.0)
    candidate = LyricsCandidate(
        "Example Song",
        "Example Artist",
        "Album",
        180.0,
        "Lyrics",
        None,
        False,
        "LyricsDB",
        provider_confidence=63.0,
    )

    assert score_candidate(track, candidate) == 63.0
