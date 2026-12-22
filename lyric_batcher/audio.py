"""Audio metadata inspection and format-specific lyrics tag read/write helpers."""

from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path
from typing import Any

from mutagen import File as MutagenFile
from mutagen.aiff import AIFF
from mutagen.id3 import ID3, SYLT, USLT
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.wave import WAVE

from lyric_batcher.models import TrackMetadata

LOGGER = logging.getLogger(__name__)

AUDIO_EXTENSIONS = frozenset(
    {
        ".aif",
        ".aiff",
        ".ape",
        ".asf",
        ".flac",
        ".m4a",
        ".m4b",
        ".m4p",
        ".mp3",
        ".mp4",
        ".mpc",
        ".oga",
        ".ogg",
        ".opus",
        ".ofr",
        ".ofs",
        ".spx",
        ".tta",
        ".wma",
        ".wav",
        ".wave",
        ".wv",
    }
)

_FILENAME_SEPARATOR = re.compile(r"\s+[-–—]\s+")
_LRC_TIMESTAMP = re.compile(r"\[(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?\]")


def is_audio_file(path: Path) -> bool:
    """Return whether the file extension is handled by Mutagen in this app."""
    return path.suffix.casefold() in AUDIO_EXTENSIONS


def read_track_metadata(path: Path) -> TrackMetadata | None:
    """Read title, artist, album and duration, falling back to the file name."""
    try:
        audio = MutagenFile(path, easy=False)
    except Exception:
        LOGGER.exception("Unable to parse audio file %s", path)
        return None
    if audio is None:
        return None

    tags = getattr(audio, "tags", None)
    title = _first_tag(tags, ("TIT2", "©nam", "title", "TITLE"))
    artist = _first_tag(tags, ("TPE1", "©ART", "artist", "ARTIST", "Author"))
    album = _first_tag(tags, ("TALB", "©alb", "album", "ALBUM", "WM/AlbumTitle"))

    filename_artist, filename_title = _split_filename(path.stem)
    title = title or filename_title
    artist = artist or filename_artist
    duration = getattr(getattr(audio, "info", None), "length", None)
    try:
        parsed_duration = None if duration is None else float(duration)
    except (TypeError, ValueError):
        parsed_duration = None

    if not title:
        return None
    return TrackMetadata(
        path=path,
        title=title,
        artist=artist,
        album=album,
        duration=parsed_duration,
    )


def read_existing_lyrics(path: Path) -> str:
    """Read lyrics from the common ID3, MP4, Vorbis-comment and ASF tag fields."""
    try:
        audio = MutagenFile(path, easy=False)
    except Exception:
        LOGGER.exception("Unable to inspect existing lyrics in %s", path)
        raise
    if audio is None:
        return ""
    tags = getattr(audio, "tags", None)
    if tags is None:
        return ""

    if isinstance(tags, ID3):
        plain_frames = [frame.text for frame in tags.getall("USLT") if frame.text]
        if plain_frames:
            return "\n".join(plain_frames).strip()
        synced_lines = [
            text
            for frame in tags.getall("SYLT")
            for text, _timestamp in frame.text
            if text
        ]
        return "\n".join(synced_lines).strip()

    for key in ("©lyr", "LYRICS", "lyrics", "WM/Lyrics", "Lyrics"):
        value = _get_mapping_value(tags, key)
        text = _tag_value_to_text(value)
        if text:
            return text
    return ""


def write_lyrics(path: Path, lyrics: str, *, synced: bool = False) -> None:
    """Write lyrics to the conventional lyrics field for the file's container."""
    audio = MutagenFile(path, easy=False)
    if audio is None:
        raise ValueError(f"Unsupported audio container: {path.name}")

    if isinstance(audio, (AIFF, MP3, WAVE)) or isinstance(
        getattr(audio, "tags", None), ID3
    ):
        if audio.tags is None:
            audio.add_tags()
        assert isinstance(audio.tags, ID3)
        audio.tags.delall("USLT")
        audio.tags.delall("SYLT")
        plain_text = _plain_text_from_lrc(lyrics) if synced else lyrics
        audio.tags.add(USLT(encoding=3, lang="und", desc="Lyric Batcher", text=plain_text))
        if synced:
            timed_lines = parse_lrc_timestamps(lyrics)
            if timed_lines:
                audio.tags.add(
                    SYLT(
                        encoding=3,
                        lang="und",
                        format=2,
                        type=1,
                        desc="Lyric Batcher",
                        text=timed_lines,
                    )
                )
        if isinstance(audio, MP3):
            # Keep existing ID3v2.3/v2.4 files in their current major version.
            target_version = 4 if audio.tags.version[1] >= 4 else 3
            audio.save(v2_version=target_version)
        else:
            audio.save()
        return

    if isinstance(audio, MP4):
        if audio.tags is None:
            audio.add_tags()
        assert audio.tags is not None
        audio.tags["©lyr"] = [lyrics]
        audio.save()
        return

    if getattr(audio, "tags", None) is None:
        add_tags = getattr(audio, "add_tags", None)
        if add_tags is None:
            raise ValueError(f"Audio format does not support writable tags: {path.name}")
        add_tags()

    tags = audio.tags
    if tags is None:
        raise ValueError(f"Unable to create metadata tags for {path.name}")

    # Vorbis comments (FLAC/Ogg/Opus), APE and ASF all accept a lyrics text field.
    if path.suffix.casefold() in {".wma", ".asf"}:
        tags["WM/Lyrics"] = [lyrics]
    elif path.suffix.casefold() in {".ape", ".wv", ".mpc", ".tta", ".ofr", ".ofs"}:
        tags["Lyrics"] = lyrics
    else:
        tags["LYRICS"] = [lyrics]
    audio.save()


def _split_filename(stem: str) -> tuple[str, str]:
    parts = _FILENAME_SEPARATOR.split(stem, maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return "", stem.strip()


def _first_tag(tags: Any, keys: tuple[str, ...]) -> str:
    if tags is None:
        return ""
    for key in keys:
        value = _get_mapping_value(tags, key)
        text = _tag_value_to_text(value)
        if text:
            return text
    return ""


def _get_mapping_value(tags: Any, requested_key: str) -> Any:
    try:
        if requested_key in tags:
            return tags[requested_key]
    except (TypeError, KeyError):
        pass

    requested_folded = requested_key.casefold()
    try:
        for key in tags.keys():
            if str(key).casefold() == requested_folded:
                return tags[key]
    except (AttributeError, TypeError):
        return None
    return None


def _tag_value_to_text(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "text"):
        value = value.text
    if isinstance(value, (list, tuple)):
        parts = [_tag_value_to_text(item) for item in value]
        return "\n".join(part for part in parts if part).strip()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace").strip()
    return str(value).strip()


def parse_lrc_timestamps(lyrics: str) -> list[tuple[str, int]]:
    """Convert LRC timestamps to ID3 SYLT (text, milliseconds) entries."""
    timed_lines: list[tuple[str, int]] = []
    for line in lyrics.splitlines():
        timestamps = list(_LRC_TIMESTAMP.finditer(line))
        if not timestamps:
            continue
        text = _LRC_TIMESTAMP.sub("", line).strip()
        if not text:
            continue
        for match in timestamps:
            minutes = int(match.group(1))
            seconds = int(match.group(2))
            fraction = match.group(3) or "0"
            milliseconds = int(fraction.ljust(3, "0")[:3])
            timed_lines.append((text, (minutes * 60 + seconds) * 1000 + milliseconds))
    return sorted(timed_lines, key=lambda item: item[1])


def _plain_text_from_lrc(lyrics: str) -> str:
    """Remove LRC timestamps when creating the unsynchronized ID3 companion frame."""
    return "\n".join(_LRC_TIMESTAMP.sub("", line).strip() for line in lyrics.splitlines()).strip()


def backup_file(path: Path) -> Path:
    """Create a sibling backup before changing tags; the caller must remove it."""
    backup = path.with_name(f".{path.name}.lyric-batcher.bak")
    shutil.copy2(path, backup)
    return backup
