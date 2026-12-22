from pathlib import Path

from lyric_batcher.models import LyricsCandidate, TrackMetadata
from lyric_batcher.processor import LyricsProcessor


class StaticProvider:
    def __init__(self, candidate: LyricsCandidate | None) -> None:
        self.candidate = candidate
        self.name = "test"

    def find(self, track: TrackMetadata) -> LyricsCandidate | None:
        return self.candidate

    def close(self) -> None:
        pass


def test_candidate_without_lyrics_does_not_block_a_fallback_provider() -> None:
    track = TrackMetadata(Path("track.mp3"), "Example Song", "Example Artist", "", None)
    empty_candidate = LyricsCandidate(
        "Example Song", "Example Artist", "", None, None, None, False, "empty"
    )
    lyrics_candidate = LyricsCandidate(
        "Example Song", "Example Artist", "", None, "Found lyrics", None, False, "fallback"
    )
    processor = LyricsProcessor.__new__(LyricsProcessor)
    processor.providers = [StaticProvider(empty_candidate), StaticProvider(lyrics_candidate)]

    candidate, confidence = processor._find_candidate(track)

    assert candidate is lyrics_candidate
    assert confidence == 100.0
