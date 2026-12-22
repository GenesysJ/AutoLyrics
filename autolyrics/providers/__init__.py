"""Built-in lyrics provider implementations."""

from autolyrics.providers.lrclib import LrclibProvider
from autolyrics.providers.lyrics_ovh import LyricsOvhProvider
from autolyrics.providers.lyricsdb import LyricsDbProvider

__all__ = ["LrclibProvider", "LyricsDbProvider", "LyricsOvhProvider"]
