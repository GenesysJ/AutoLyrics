"""Orchestrate provider lookups, fuzzy validation and safe tag writes."""

from __future__ import annotations

import html
import logging
import os
from collections.abc import Callable
from pathlib import Path

from lyric_batcher.audio import (
    backup_file,
    is_audio_file,
    read_existing_lyrics,
    read_track_metadata,
    write_lyrics,
)
from lyric_batcher.config import Settings
from lyric_batcher.models import (
    FileResult,
    LyricsCandidate,
    ProcessingOptions,
    ProcessingSummary,
    TrackMetadata,
)
from lyric_batcher.normalization import score_candidate
from lyric_batcher.providers import LrclibProvider, LyricsOvhProvider
from lyric_batcher.providers.base import LyricsProvider

LOGGER = logging.getLogger(__name__)
ProgressCallback = Callable[[int, int, FileResult], None]


class LyricsProcessor:
    """Process an audio collection without losing files when lyrics are missing."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.providers: list[LyricsProvider] = [LrclibProvider(settings)]
        if settings.enable_lyrics_ovh:
            self.providers.append(LyricsOvhProvider(settings))

    def close(self) -> None:
        for provider in self.providers:
            provider.close()

    def process_directory(
        self,
        root: Path,
        options: ProcessingOptions,
        progress_callback: ProgressCallback | None = None,
    ) -> ProcessingSummary:
        """Enrich each supported audio file under ``root`` in deterministic order."""
        audio_files = sorted(
            (path for path in root.rglob("*") if path.is_file() and is_audio_file(path)),
            key=lambda path: str(path).casefold(),
        )
        summary = ProcessingSummary(total_audio_files=len(audio_files))

        for index, path in enumerate(audio_files, start=1):
            result = self._process_one(path, root, options)
            summary.results.append(result)
            summary.processed_files += 1
            if result.status in {"lyrics_added", "lyrics_added_synced"}:
                summary.added += 1
            elif result.status in {"already_has_lyrics", "instrumental"}:
                summary.skipped += 1
            elif result.status in {"not_found", "low_confidence"}:
                summary.not_found += 1
            elif result.status in {"error", "unsupported"}:
                summary.errors += 1
            if progress_callback is not None:
                progress_callback(index, len(audio_files), result)
        return summary

    def _process_one(
        self,
        path: Path,
        root: Path,
        options: ProcessingOptions,
    ) -> FileResult:
        relative_name = str(path.relative_to(root))
        try:
            metadata = read_track_metadata(path)
            if metadata is None:
                return FileResult(
                    filename=relative_name,
                    status="unsupported",
                    message="The audio file could not be parsed or has no usable title.",
                )

            existing_lyrics = read_existing_lyrics(path)
            if existing_lyrics and not options.overwrite:
                return FileResult(
                    filename=relative_name,
                    status="already_has_lyrics",
                    message="Existing lyrics were preserved (overwrite is disabled).",
                )

            candidate, confidence = self._find_candidate(metadata)
            if candidate is None:
                return FileResult(
                    filename=relative_name,
                    status="not_found",
                    message="No suitable lyrics were found. Original audio was kept.",
                )

            if confidence < options.min_confidence:
                return FileResult(
                    filename=relative_name,
                    status="low_confidence",
                    message=(
                        f"Best match scored {confidence:.1f}/100, below the "
                        f"{options.min_confidence:.1f} threshold. Original audio was kept."
                    ),
                    source=candidate.source,
                    confidence=confidence,
                    matched_title=candidate.title,
                    matched_artist=candidate.artist,
                )

            if candidate.instrumental:
                return FileResult(
                    filename=relative_name,
                    status="instrumental",
                    message=(
                        "The provider marks this recording as instrumental; "
                        "no tag was changed."
                    ),
                    source=candidate.source,
                    confidence=confidence,
                    matched_title=candidate.title,
                    matched_artist=candidate.artist,
                )

            lyrics, is_synced = _select_lyrics(candidate, options.prefer_synced)
            if not lyrics:
                return FileResult(
                    filename=relative_name,
                    status="not_found",
                    message=(
                        "A track match was found, but it contains no usable lyrics. "
                        "Original kept."
                    ),
                    source=candidate.source,
                    confidence=confidence,
                    matched_title=candidate.title,
                    matched_artist=candidate.artist,
                )

            backup = backup_file(path)
            try:
                write_lyrics(path, lyrics, synced=is_synced)
            except Exception:
                os.replace(backup, path)
                raise
            else:
                backup.unlink(missing_ok=True)

            return FileResult(
                filename=relative_name,
                status="lyrics_added_synced" if is_synced else "lyrics_added",
                message="Lyrics were added to the audio metadata.",
                source=candidate.source,
                confidence=confidence,
                matched_title=candidate.title,
                matched_artist=candidate.artist,
            )
        except Exception as exc:
            LOGGER.exception("Failed to process %s", path)
            return FileResult(
                filename=relative_name,
                status="error",
                message=(
                    "Processing failed; the original upload was retained "
                    f"({type(exc).__name__})."
                ),
            )

    def _find_candidate(self, track: TrackMetadata) -> tuple[LyricsCandidate | None, float]:
        best_candidate: LyricsCandidate | None = None
        best_score = 0.0
        for provider in self.providers:
            try:
                candidate = provider.find(track)
            except Exception:
                LOGGER.exception("Provider %s failed for %s", provider.name, track.path.name)
                continue
            if candidate is None:
                continue
            has_lyrics = bool(
                (candidate.plain_lyrics or "").strip()
                or (candidate.synced_lyrics or "").strip()
            )
            if not candidate.instrumental and not has_lyrics:
                continue
            score = score_candidate(track, candidate)
            if score > best_score:
                best_candidate = candidate
                best_score = score
            if score >= 98.0:
                break
        return best_candidate, best_score


def _select_lyrics(candidate: LyricsCandidate, prefer_synced: bool) -> tuple[str, bool]:
    synced = _clean_lyrics(candidate.synced_lyrics)
    plain = _clean_lyrics(candidate.plain_lyrics)
    if prefer_synced and synced:
        return synced, True
    if plain:
        return plain, False
    if synced:
        return synced, True
    return "", False


def _clean_lyrics(value: str | None) -> str:
    if not value:
        return ""
    cleaned = html.unescape(value).replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in cleaned.splitlines()]
    return "\n".join(lines).strip()
