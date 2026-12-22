"""Built-in lyrics provider implementations."""

from lyric_batcher.providers.lrclib import LrclibProvider
from lyric_batcher.providers.lyrics_ovh import LyricsOvhProvider

__all__ = ["LrclibProvider", "LyricsOvhProvider"]
