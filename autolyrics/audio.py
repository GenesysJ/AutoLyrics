"""Audio metadata inspection, compatible lyrics writes and read-after-write verification."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from mutagen import File as MutagenFile
from mutagen.aiff import AIFF
from mutagen.id3 import (
    ID3,
    SYLT,
    TALB,
    TCOM,
    TCON,
    TDRC,
    TIT2,
    TPE1,
    TPE2,
    TRCK,
    TSRC,
    TXXX,
    USLT,
)
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4FreeForm
from mutagen.wave import WAVE

from autolyrics.models import TrackMetadata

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
_TRACK_NUMBER_PREFIX = re.compile(r"^\s*\d{1,3}\s*[._-]\s*")
_LRC_TIMESTAMP = re.compile(r"\[(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?\]")
_FRENCH_WORDS = frozenset(
    {
        "je",
        "j",
        "tu",
        "nous",
        "vous",
        "que",
        "qui",
        "dans",
        "avec",
        "des",
        "les",
        "une",
        "est",
        "pas",
        "sur",
        "mon",
        "ma",
        "mes",
        "pour",
        "aux",
        "mais",
        "elle",
        "il",
        "et",
        "le",
        "la",
        "un",
        "ce",
        "cette",
        "suis",
    }
)


def is_audio_file(path: Path) -> bool:
    """Return whether the file extension is handled by Mutagen in this app."""
    return path.suffix.casefold() in AUDIO_EXTENSIONS


def read_track_metadata(path: Path) -> TrackMetadata | None:
    """Read useful music tags, with a careful filename fallback."""
    try:
        audio = MutagenFile(path, easy=False)
    except Exception:
        return None
    if audio is None:
        return None

    tags = getattr(audio, "tags", None)
    title = _first_tag(tags, ("TIT2", "©nam", "title", "TITLE"))
    artist = _first_tag(
        tags,
        ("TPE1", "©ART", "artist", "ARTIST", "Author", "TXXX:Author", "WM/Author"),
    )
    album = _first_tag(tags, ("TALB", "©alb", "album", "ALBUM", "WM/AlbumTitle"))
    album_artist = _first_tag(tags, ("TPE2", "aART", "albumartist", "album_artist", "ALBUMARTIST"))
    composer = _first_tag(tags, ("TCOM", "©wrt", "composer", "COMPOSER", "WM/Composer"))
    date = _first_tag(tags, ("TDRC", "©day", "date", "DATE", "year"))
    genre = _first_tag(tags, ("TCON", "©gen", "genre", "GENRE"))
    track_number = _first_tag(tags, ("TRCK", "trkn", "tracknumber", "TRACKNUMBER"))
    if not track_number:
        filename_number = re.match(r"^\s*(\d{1,3})\s*[._-]\s*", path.stem)
        track_number = filename_number.group(1) if filename_number else ""
    isrc = _first_tag(tags, ("TSRC", "ISRC", "isrc", "----:com.apple.iTunes:ISRC"))
    movie_title = _first_tag(tags, ("MOVIE", "Movie", "TXXX:Movie", "----:com.apple.iTunes:Movie"))
    musicbrainz_id = _first_tag(
        tags,
        ("TXXX:MusicBrainz Track Id", "MusicBrainz Track Id", "MUSICBRAINZ_TRACKID"),
    )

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
        isrc=isrc.upper().replace("-", ""),
        album_artist=album_artist,
        composer=composer,
        date=date,
        genre=genre,
        track_number=track_number,
        movie_title=movie_title,
        musicbrainz_id=musicbrainz_id,
    )


def read_existing_lyrics(path: Path) -> str:
    """Read plain lyrics from common ID3, MP4, Vorbis-comment and ASF fields."""
    audio = MutagenFile(path, easy=False)
    if audio is None:
        return ""
    tags = getattr(audio, "tags", None)
    if tags is None:
        return ""

    if isinstance(tags, ID3):
        frames = [frame for frame in tags.getall("USLT") if frame.text and frame.text.strip()]
        if frames:
            # Empty descriptors are the conventional/default ID3 lyrics frame.
            frames.sort(key=lambda frame: (bool(frame.desc), frame.lang == "und"))
            return str(frames[0].text).strip()
        synced = [
            (timestamp, text)
            for frame in tags.getall("SYLT")
            for text, timestamp in frame.text
            if text and text.strip()
        ]
        return "\n".join(text for _timestamp, text in sorted(synced)).strip()

    for key in ("©lyr", "LYRICS", "lyrics", "UNSYNCEDLYRICS", "WM/Lyrics", "Lyrics"):
        text = _tag_value_to_text(_get_mapping_value(tags, key))
        if text:
            return text
    return ""


def read_existing_synced_lyrics(path: Path) -> str:
    """Read ID3 synchronized lyrics and serialize them as millisecond-precision LRC."""
    audio = MutagenFile(path, easy=False)
    tags = getattr(audio, "tags", None) if audio is not None else None
    if not isinstance(tags, ID3):
        return ""
    frames = tags.getall("SYLT")
    if not frames:
        return ""
    entries = sorted(
        ((timestamp, text) for frame in frames for text, timestamp in frame.text if text.strip()),
        key=lambda item: item[0],
    )
    lines: list[str] = []
    for milliseconds, text in entries:
        minutes, remaining = divmod(max(0, milliseconds), 60_000)
        seconds, millis = divmod(remaining, 1_000)
        lines.append(f"[{minutes:02d}:{seconds:02d}.{millis:03d}]{text}")
    return "\n".join(lines)


def normalize_existing_lyrics(path: Path) -> tuple[bool, str | None]:
    """Normalize legacy ID3 lyrics descriptors/languages without changing their text."""
    audio = MutagenFile(path, easy=False)
    tags = getattr(audio, "tags", None) if audio is not None else None
    if not isinstance(tags, ID3):
        return False, None

    unsynced_frames = [frame for frame in tags.getall("USLT") if frame.text and frame.text.strip()]
    synced_frames = tags.getall("SYLT")
    if not unsynced_frames and not synced_frames:
        return False, None

    changed = False
    if unsynced_frames:
        primary = sorted(
            unsynced_frames,
            key=lambda frame: (bool(frame.desc), frame.lang == "und"),
        )[0]
        desired_language = _guess_id3_language(str(primary.text))
        if primary.desc or primary.lang == "und" or primary.encoding != 3:
            changed = True
            tags.delall("USLT")
            tags.add(
                USLT(
                    encoding=3,
                    lang=desired_language,
                    desc="",
                    text=str(primary.text),
                )
            )
            for frame in unsynced_frames:
                if frame is primary:
                    continue
                tags.add(frame)

    normalized_synced: list[SYLT] = []
    for frame in synced_frames:
        if frame.desc or frame.lang == "und" or frame.encoding != 3:
            changed = True
            normalized_synced.append(
                SYLT(
                    encoding=3,
                    lang=_guess_id3_language(" ".join(text for text, _time in frame.text)),
                    format=frame.format,
                    type=frame.type,
                    desc="",
                    text=frame.text,
                )
            )
        else:
            normalized_synced.append(frame)
    if changed:
        if synced_frames:
            tags.delall("SYLT")
            for frame in normalized_synced:
                tags.add(frame)
        _save_audio(audio, tags)
        return True, "ID3 USLT" + (" + SYLT" if synced_frames else "")
    return False, None


def write_lyrics(path: Path, lyrics: str, *, synced: bool = False) -> str:
    """Write lyrics using each container's standard field and return the tag name."""
    audio = MutagenFile(path, easy=False)
    if audio is None:
        raise ValueError(f"Unsupported audio container: {path.name}")

    timed_lines = parse_lrc_timestamps(lyrics) if synced else []
    plain_text = _plain_text_from_lrc(lyrics) if timed_lines else lyrics.strip()
    has_native_sync = bool(timed_lines)

    if isinstance(audio, (AIFF, MP3, WAVE)) or isinstance(getattr(audio, "tags", None), ID3):
        if audio.tags is None:
            audio.add_tags()
        if not isinstance(audio.tags, ID3):
            raise TypeError(f"Expected ID3 tags for {path.name}")
        audio.tags.delall("USLT")
        audio.tags.delall("SYLT")
        language = _guess_id3_language(plain_text)
        # Empty descriptor + ISO-639-2 code maximizes compatibility with players.
        audio.tags.add(USLT(encoding=3, lang=language, desc="", text=plain_text))
        if has_native_sync:
            audio.tags.add(
                SYLT(
                    encoding=3,
                    lang=language,
                    format=2,
                    type=1,
                    desc="",
                    text=timed_lines,
                )
            )
        _save_audio(audio, audio.tags)
        return "ID3 USLT" + (" + SYLT" if has_native_sync else "")

    if isinstance(audio, MP4):
        if audio.tags is None:
            audio.add_tags()
        assert audio.tags is not None
        audio.tags["©lyr"] = [plain_text]
        audio.save()
        return "MP4 ©lyr"

    if getattr(audio, "tags", None) is None:
        add_tags = getattr(audio, "add_tags", None)
        if add_tags is None:
            raise ValueError(f"Audio format does not support writable tags: {path.name}")
        add_tags()
    tags = audio.tags
    if tags is None:
        raise ValueError(f"Unable to create metadata tags for {path.name}")

    if path.suffix.casefold() in {".wma", ".asf"}:
        tags["WM/Lyrics"] = [plain_text]
        tag_name = "ASF WM/Lyrics"
    elif path.suffix.casefold() in {".ape", ".wv", ".mpc", ".tta", ".ofr", ".ofs"}:
        tags["Lyrics"] = plain_text
        tag_name = "APE Lyrics"
    else:
        tags["LYRICS"] = [plain_text]
        tag_name = "Vorbis LYRICS"
    audio.save()
    return tag_name


def verify_lyrics_write(
    path: Path,
    expected_lyrics: str,
    *,
    synced: bool = False,
    expected_synced_lyrics: str | None = None,
) -> bool:
    """Reopen the file and verify plain text plus optional synchronized timestamps."""
    actual = read_existing_lyrics(path)
    expected = (
        _plain_text_from_lrc(expected_lyrics)
        if parse_lrc_timestamps(expected_lyrics)
        else expected_lyrics
    )
    normalized_actual = _normalize_lyrics_for_verification(actual)
    normalized_expected = _normalize_lyrics_for_verification(expected)
    plain_matches = normalized_actual == normalized_expected
    if not plain_matches:
        return False

    if expected_synced_lyrics is not None:
        expected_timed = parse_lrc_timestamps(expected_synced_lyrics)
        actual_timed = parse_lrc_timestamps(read_existing_synced_lyrics(path))
        return bool(expected_timed) and actual_timed == expected_timed
    if not synced:
        return True
    expected_timed = parse_lrc_timestamps(expected_lyrics)
    actual_timed = parse_lrc_timestamps(read_existing_synced_lyrics(path))
    return bool(expected_timed) and actual_timed == expected_timed


def write_missing_metadata(path: Path, metadata: TrackMetadata) -> list[str]:
    """Fill empty metadata fields only; never overwrite existing user tags."""
    audio = MutagenFile(path, easy=False)
    if audio is None:
        raise ValueError(f"Unsupported audio container: {path.name}")
    tags = getattr(audio, "tags", None)
    if tags is None:
        add_tags = getattr(audio, "add_tags", None)
        if add_tags is None:
            return []
        add_tags()
        tags = audio.tags
    if tags is None:
        return []

    written: list[str] = []
    values = {
        "title": metadata.title,
        "artist": metadata.artist,
        "album": metadata.album,
        "album_artist": metadata.album_artist,
        "composer": metadata.composer,
        "date": metadata.date,
        "genre": metadata.genre,
        "track_number": metadata.track_number,
        "isrc": metadata.isrc,
        "movie_title": metadata.movie_title,
    }
    if isinstance(tags, ID3):
        frame_map: dict[str, tuple[type[Any], str]] = {
            "title": (TIT2, "TIT2"),
            "artist": (TPE1, "TPE1"),
            "album": (TALB, "TALB"),
            "album_artist": (TPE2, "TPE2"),
            "composer": (TCOM, "TCOM"),
            "date": (TDRC, "TDRC"),
            "genre": (TCON, "TCON"),
            "track_number": (TRCK, "TRCK"),
            "isrc": (TSRC, "TSRC"),
        }
        for field_name, (frame_type, frame_id) in frame_map.items():
            value = values[field_name]
            if value and not _first_tag(tags, (frame_id,)):
                tags.add(frame_type(encoding=3, text=value))
                written.append(field_name)
        if values["movie_title"] and not _first_tag(tags, ("TXXX:Movie",)):
            tags.add(TXXX(encoding=3, desc="Movie", text=values["movie_title"]))
            written.append("movie_title")
        if written:
            _save_audio(audio, tags)
        return written

    if isinstance(audio, MP4):
        atoms = {
            "title": "©nam",
            "artist": "©ART",
            "album": "©alb",
            "album_artist": "aART",
            "composer": "©wrt",
            "date": "©day",
            "genre": "©gen",
        }
        for field_name, atom in atoms.items():
            value = values[field_name]
            if value and not _tag_value_to_text(_get_mapping_value(tags, atom)):
                tags[atom] = [value]
                written.append(field_name)
        if values["track_number"] and not _tag_value_to_text(_get_mapping_value(tags, "trkn")):
            tags["trkn"] = [_parse_mp4_track_number(values["track_number"])]
            written.append("track_number")
        for field_name, atom in (
            ("isrc", "----:com.apple.iTunes:ISRC"),
            ("movie_title", "----:com.apple.iTunes:Movie"),
        ):
            value = values[field_name]
            if value and not _tag_value_to_text(_get_mapping_value(tags, atom)):
                tags[atom] = [
                    MP4FreeForm(value.encode("utf-8"), dataformat=MP4FreeForm.FORMAT_TEXT)
                ]
                written.append(field_name)
        if written:
            audio.save()
        return written

    generic_map = {
        "title": "TITLE",
        "artist": "ARTIST",
        "album": "ALBUM",
        "album_artist": "ALBUMARTIST",
        "composer": "COMPOSER",
        "date": "DATE",
        "genre": "GENRE",
        "track_number": "TRACKNUMBER",
        "isrc": "ISRC",
        "movie_title": "MOVIE",
    }
    for field_name, key in generic_map.items():
        value = values[field_name]
        if value and not _tag_value_to_text(_get_mapping_value(tags, key)):
            tags[key] = [value]
            written.append(field_name)
    if written:
        audio.save()
    return written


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


def _split_filename(stem: str) -> tuple[str, str]:
    """Parse common ``Artist - Title`` names without treating track numbers as artists."""
    cleaned = _TRACK_NUMBER_PREFIX.sub("", stem, count=1).strip()
    parts = _FILENAME_SEPARATOR.split(cleaned, maxsplit=1)
    if len(parts) == 2:
        artist = parts[0].strip()
        title = _TRACK_NUMBER_PREFIX.sub("", parts[1].strip(), count=1)
        return artist, title
    return "", cleaned


def _first_tag(tags: Any, keys: tuple[str, ...]) -> str:
    if tags is None:
        return ""
    for key in keys:
        text = _tag_value_to_text(_get_mapping_value(tags, key))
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


def _plain_text_from_lrc(lyrics: str) -> str:
    """Remove timestamps and LRC metadata directives from the plain-text companion."""
    metadata_line = re.compile(
        r"^\s*\[(?:ar|ti|al|by|re|ve|length|offset|la|au|tool|kana):.*\]\s*$",
        re.IGNORECASE,
    )
    plain_lines: list[str] = []
    for line in lyrics.splitlines():
        if metadata_line.match(line):
            continue
        cleaned = _LRC_TIMESTAMP.sub("", line).strip()
        if cleaned:
            plain_lines.append(cleaned)
    return "\n".join(plain_lines).strip()


def _normalize_lyrics_for_verification(value: str) -> str:
    lines = value.replace("\r", "\n").splitlines()
    return "\n".join(line.strip() for line in lines if line.strip())


def _guess_id3_language(lyrics: str) -> str:
    words = set(re.findall(r"[a-zà-ÿ']+", lyrics.casefold()))
    french_count = len(words & _FRENCH_WORDS)
    return "fre" if french_count >= 2 else "eng"


def _parse_mp4_track_number(value: str) -> tuple[int, int]:
    match = re.match(r"\s*(\d+)(?:\s*/\s*(\d+))?", value)
    if match is None:
        return 0, 0
    return int(match.group(1)), int(match.group(2) or 0)


def _save_audio(audio: Any, tags: ID3) -> None:
    if isinstance(audio, MP3):
        audio.save(v2_version=4 if tags.version[1] >= 4 else 3)
    else:
        audio.save()


def backup_file(path: Path) -> Path:
    """Create a same-directory backup for an atomic rollback after tag-write failure."""
    backup = path.with_name(f".{path.name}.autolyrics-backup")
    shutil.copy2(path, backup)
    return backup
