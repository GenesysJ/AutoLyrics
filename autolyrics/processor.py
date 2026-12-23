"""Orchestrate metadata enrichment, duplicate detection and verified lyric writes."""

from __future__ import annotations

import html
import logging
import os
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TypedDict

from autolyrics.audio import (
    backup_file,
    is_audio_file,
    normalize_existing_lyrics,
    parse_lrc_timestamps,
    read_existing_lyrics,
    read_existing_synced_lyrics,
    read_track_metadata,
    verify_lyrics_write,
    write_lyrics,
    write_missing_metadata,
)
from autolyrics.config import Settings
from autolyrics.dedup import DuplicateIndex, hash_file, metadata_identity_key
from autolyrics.metadata import MusicBrainzEnricher
from autolyrics.models import (
    FileResult,
    LyricsCandidate,
    ProcessingOptions,
    ProcessingSummary,
    TrackMetadata,
)
from autolyrics.normalization import score_candidate
from autolyrics.providers import LrclibProvider, LyricsDbProvider, LyricsOvhProvider
from autolyrics.providers.base import LyricsProvider

LOGGER = logging.getLogger(__name__)
ProgressCallback = Callable[[int, int, FileResult], None]
_RETRYABLE_STATUSES = {"error"}


class LyricsProcessor:
    """Process an audio collection without losing files or claiming unverified writes."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.providers: list[LyricsProvider] = [LrclibProvider(settings)]
        if settings.enable_lyricsdb:
            self.providers.append(LyricsDbProvider(settings))
        if settings.enable_lyrics_ovh:
            self.providers.append(LyricsOvhProvider(settings))
        self.metadata_enricher = MusicBrainzEnricher(settings)
        self.duplicate_index = DuplicateIndex(settings.data_dir / "duplicates.sqlite3")

    def close(self) -> None:
        """Close each provider's HTTP resources."""
        for provider in self.providers:
            provider.close()
        self.metadata_enricher.close()

    def process_file(
        self,
        path: Path,
        options: ProcessingOptions | None = None,
        *,
        job_id: str = "library-integration",
    ) -> FileResult:
        """Process one file in place, preserving existing lyrics and the original audio stream."""
        if not path.is_file() or not is_audio_file(path):
            return FileResult(
                filename=path.name,
                status="unsupported",
                message="Le fichier n'est pas un fichier audio pris en charge.",
            )

        selected_options = replace(
            options or ProcessingOptions(),
            skip_duplicates=False,
            overwrite=False,
        )
        result, _reserved_digest = self._process_one(
            path,
            path.parent,
            selected_options,
            job_id,
        )
        return result

    def process_directory(
        self,
        root: Path,
        options: ProcessingOptions,
        progress_callback: ProgressCallback | None = None,
        *,
        job_id: str = "local-run",
    ) -> ProcessingSummary:
        """Process supported audio files once each, including duplicates in the same upload."""
        audio_files = sorted(
            (path for path in root.rglob("*") if path.is_file() and is_audio_file(path)),
            key=lambda path: str(path).casefold(),
        )
        summary = ProcessingSummary(total_audio_files=len(audio_files))
        batch_hashes: dict[str, Path] = {}
        batch_identities: dict[str, tuple[Path, float | None]] = {}

        for index, path in enumerate(audio_files, start=1):
            result: FileResult | None = None
            try:
                digest = hash_file(path)
                original_metadata = read_track_metadata(path)
            except OSError as exc:
                result = FileResult(
                    filename=str(path.relative_to(root)),
                    status="error",
                    message=f"The file could not be read ({type(exc).__name__}: {exc}).",
                )
                digest = None
                original_metadata = None
            if result is None and options.skip_duplicates and digest:
                previous_path = batch_hashes.get(digest)
                duplicate_kind = "sha256" if previous_path else None
                if previous_path is None and original_metadata is not None:
                    identity = metadata_identity_key(original_metadata)
                    previous_identity = batch_identities.get(identity) if identity else None
                    if previous_identity is not None:
                        prior_path, prior_duration = previous_identity
                        if _durations_match(original_metadata.duration, prior_duration):
                            previous_path = prior_path
                            duplicate_kind = "metadata"
                if previous_path is not None:
                    copied = False
                    previous_has_lyrics = False
                    if previous_path.is_file():
                        try:
                            previous_has_lyrics = bool(read_existing_lyrics(previous_path))
                            if previous_path.resolve() != path.resolve():
                                if duplicate_kind == "sha256" and previous_has_lyrics:
                                    shutil.copy2(previous_path, path)
                                    copied = True
                                elif duplicate_kind == "metadata":
                                    copied = _reuse_processed_tags(previous_path, path)
                        except (OSError, ValueError):
                            LOGGER.exception("Unable to reuse duplicate result for %s", path)
                    metadata_fields = _metadata_fields(original_metadata)
                    if copied and previous_has_lyrics:
                        message = (
                            "Duplicate detected. Previously verified lyrics and tags were reused."
                        )
                    elif copied:
                        message = (
                            "Duplicate detected. Missing metadata was reused where possible; "
                            "the audio stream was preserved."
                        )
                    else:
                        message = "Duplicate track detected. This audio copy was kept unchanged."
                    result = FileResult(
                        filename=str(path.relative_to(root)),
                        status="duplicate",
                        message=message,
                        **metadata_fields,
                    )

            if result is None:
                result, reserved_digest = self._process_one(
                    path,
                    root,
                    options,
                    job_id,
                    original_digest=digest,
                )
                if reserved_digest:
                    self.duplicate_index.finish(
                        reserved_digest,
                        successful=result.status not in _RETRYABLE_STATUSES,
                        processed_path=path,
                    )

            if options.skip_duplicates and digest:
                batch_hashes.setdefault(digest, path)
                if original_metadata is not None:
                    identity = metadata_identity_key(original_metadata)
                    if identity:
                        batch_identities.setdefault(
                            identity,
                            (path, original_metadata.duration),
                        )

            summary.results.append(result)
            summary.processed_files += 1
            _update_summary(summary, result)
            if progress_callback is not None:
                progress_callback(index, len(audio_files), result)

        return summary

    def _process_one(
        self,
        path: Path,
        root: Path,
        options: ProcessingOptions,
        job_id: str,
        *,
        original_digest: str | None = None,
    ) -> tuple[FileResult, str | None]:
        relative_name = str(path.relative_to(root))
        digest: str | None = None
        try:
            metadata = read_track_metadata(path)
            if metadata is None:
                return FileResult(
                    filename=relative_name,
                    status="unsupported",
                    message="The audio file could not be parsed or has no usable title.",
                ), None

            original_metadata = metadata
            should_lookup_metadata = (
                options.deep_metadata
                or not (metadata.title and metadata.artist and metadata.album)
                or (bool(metadata.isrc) and not metadata.composer and not metadata.movie_title)
            )
            if options.enrich_metadata and should_lookup_metadata:
                metadata = self.metadata_enricher.enrich(metadata)

            if options.skip_duplicates:
                digest, is_duplicate, previous_path, duplicate_kind = self.duplicate_index.reserve(
                    path,
                    metadata,
                    job_id,
                    digest=original_digest,
                )
                if is_duplicate:
                    copied = False
                    previous_has_lyrics = False
                    if previous_path and previous_path.is_file():
                        try:
                            previous_has_lyrics = bool(read_existing_lyrics(previous_path))
                            if previous_path.resolve() != path.resolve():
                                if duplicate_kind == "sha256" and previous_has_lyrics:
                                    shutil.copy2(previous_path, path)
                                    copied = True
                                elif duplicate_kind in {"metadata", "isrc"}:
                                    copied = _reuse_processed_tags(previous_path, path)
                        except (OSError, ValueError):
                            LOGGER.exception("Unable to reuse enriched duplicate %s", path)
                    if copied and previous_has_lyrics:
                        message = (
                            "Duplicate detected. Previously verified lyrics and tags were reused."
                        )
                    elif copied:
                        message = (
                            "Duplicate detected. Missing metadata was reused where possible; "
                            "the audio stream was preserved."
                        )
                    else:
                        message = (
                            "This track was already processed. "
                            "The uploaded copy was kept unchanged."
                        )
                    return FileResult(
                        filename=relative_name,
                        status="duplicate",
                        message=message,
                        **_metadata_fields(metadata),
                    ), None

            if metadata != original_metadata:
                try:
                    write_missing_metadata(path, metadata)
                except Exception:
                    # Metadata enrichment is optional; preserve lyric lookup even if
                    # this container does not support one of the additional tags.
                    LOGGER.exception("Unable to save enriched metadata for %s", path)

            existing_lyrics = read_existing_lyrics(path)
            if existing_lyrics and not options.overwrite:
                verified_tag = None
                if options.normalize_existing_lyrics:
                    original_synced_lyrics = read_existing_synced_lyrics(path)
                    normalization_backup = backup_file(path)
                    try:
                        changed, normalized_tag = normalize_existing_lyrics(path)
                        if changed and verify_lyrics_write(
                            path,
                            existing_lyrics,
                            expected_synced_lyrics=original_synced_lyrics or None,
                        ):
                            verified_tag = normalized_tag
                            normalization_backup.unlink(missing_ok=True)
                        elif changed:
                            os.replace(normalization_backup, path)
                        else:
                            normalization_backup.unlink(missing_ok=True)
                    except Exception:
                        os.replace(normalization_backup, path)
                        LOGGER.exception("Unable to normalize existing lyrics in %s", path)
                return FileResult(
                    filename=relative_name,
                    status="already_has_lyrics",
                    message=(
                        "Existing lyrics were detected, preserved and read back successfully."
                    ),
                    verified_tag=verified_tag,
                    verification_passed=True,
                    **_metadata_fields(metadata),
                ), digest

            candidate, confidence = self._find_candidate(metadata)
            if candidate is None:
                return FileResult(
                    filename=relative_name,
                    status="not_found",
                    message=(
                        "No provider returned usable lyrics. Original audio and metadata were kept."
                    ),
                    **_metadata_fields(metadata),
                ), digest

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
                    matched_album=candidate.album or metadata.album or None,
                    **_extra_metadata_fields(metadata),
                ), digest

            if candidate.instrumental:
                return FileResult(
                    filename=relative_name,
                    status="instrumental",
                    message=(
                        "The catalog marks this recording as instrumental; no lyrics tag was added."
                    ),
                    source=candidate.source,
                    confidence=confidence,
                    matched_title=candidate.title,
                    matched_artist=candidate.artist,
                    matched_album=candidate.album or metadata.album or None,
                    verification_passed=True,
                    **_extra_metadata_fields(metadata),
                ), digest

            lyrics, requested_synced = _select_lyrics(candidate, options.prefer_synced)
            if not lyrics:
                return FileResult(
                    filename=relative_name,
                    status="not_found",
                    message="A song match was returned, but it contains no usable lyrics.",
                    source=candidate.source,
                    confidence=confidence,
                    matched_title=candidate.title,
                    matched_artist=candidate.artist,
                    matched_album=candidate.album or metadata.album or None,
                    **_extra_metadata_fields(metadata),
                ), digest

            backup = backup_file(path)
            try:
                tag_name = write_lyrics(path, lyrics, synced=requested_synced)
                actual_synced = "+ SYLT" in tag_name
                if not verify_lyrics_write(path, lyrics, synced=actual_synced):
                    raise RuntimeError(
                        "Lyrics were not fully readable after saving; "
                        "the original file was restored."
                    )
            except Exception:
                os.replace(backup, path)
                raise
            else:
                backup.unlink(missing_ok=True)

            return FileResult(
                filename=relative_name,
                status="lyrics_added_synced" if actual_synced else "lyrics_added",
                message="Lyrics were saved and independently verified in the audio metadata.",
                source=candidate.source,
                confidence=confidence,
                matched_title=candidate.title,
                matched_artist=candidate.artist,
                matched_album=candidate.album or metadata.album or None,
                verified_tag=tag_name,
                verification_passed=True,
                **_extra_metadata_fields(metadata),
            ), digest
        except Exception as exc:
            LOGGER.exception("Failed to process %s", path)
            return FileResult(
                filename=relative_name,
                status="error",
                message=(
                    "Processing failed; the original audio was retained "
                    f"({type(exc).__name__}: {exc})."
                ),
                verification_passed=False,
            ), digest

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
                (candidate.plain_lyrics or "").strip() or (candidate.synced_lyrics or "").strip()
            )
            if not candidate.instrumental and not has_lyrics:
                continue
            score = score_candidate(track, candidate)
            if score > best_score:
                best_candidate = candidate
                best_score = score
            if score >= 99.0:
                break
        return best_candidate, best_score


def _reuse_processed_tags(source: Path, destination: Path) -> bool:
    """Transfer verified lyrics and missing tags without replacing a re-encoded audio stream."""
    source_lyrics = read_existing_lyrics(source)
    source_synced = read_existing_synced_lyrics(source)
    source_metadata = read_track_metadata(source)
    lrc_text = source_synced or (source_lyrics if parse_lrc_timestamps(source_lyrics) else "")
    if not source_lyrics and not source_synced and source_metadata is None:
        return False

    backup = backup_file(destination)
    changed = False
    try:
        if lrc_text:
            tag_name = write_lyrics(destination, lrc_text, synced=True)
            native_sync = "+ SYLT" in tag_name
            if not verify_lyrics_write(destination, lrc_text, synced=native_sync):
                raise RuntimeError("Reused lyrics did not pass read-back verification.")
            changed = True
        elif source_lyrics:
            write_lyrics(destination, source_lyrics)
            if not verify_lyrics_write(destination, source_lyrics):
                raise RuntimeError("Reused lyrics did not pass read-back verification.")
            changed = True

        if source_metadata is not None:
            try:
                changed = bool(write_missing_metadata(destination, source_metadata)) or changed
            except Exception:
                LOGGER.exception("Unable to reuse extra metadata from %s", source)

        if not changed:
            backup.unlink(missing_ok=True)
            return False
    except Exception:
        os.replace(backup, destination)
        LOGGER.exception("Unable to transfer tags from duplicate %s to %s", source, destination)
        return False
    backup.unlink(missing_ok=True)
    return True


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


def _durations_match(left: float | None, right: float | None) -> bool:
    if left is None or right is None:
        return False
    return abs(left - right) <= 2.5


class ExtraMetadataFields(TypedDict, total=False):
    """Metadata fields that do not overlap with matched title/artist/album arguments."""

    composer: str | None
    movie_title: str | None
    metadata_source: str | None


class MetadataFields(ExtraMetadataFields, total=False):
    """Optional metadata fields that can safely be expanded into FileResult."""

    matched_album: str | None


def _extra_metadata_fields(metadata: TrackMetadata | None) -> ExtraMetadataFields:
    if metadata is None:
        return {}
    return {
        "composer": metadata.composer or None,
        "movie_title": metadata.movie_title or None,
        "metadata_source": metadata.metadata_source,
    }


def _metadata_fields(metadata: TrackMetadata | None) -> MetadataFields:
    if metadata is None:
        return {}
    return {
        "composer": metadata.composer or None,
        "movie_title": metadata.movie_title or None,
        "metadata_source": metadata.metadata_source,
        "matched_album": metadata.album or None,
    }


def _update_summary(summary: ProcessingSummary, result: FileResult) -> None:
    if result.status in {"lyrics_added", "lyrics_added_synced"}:
        summary.added += 1
    elif result.status in {"already_has_lyrics", "instrumental", "duplicate"}:
        summary.skipped += 1
    if result.status == "duplicate":
        summary.duplicates += 1
    elif result.status in {"not_found", "low_confidence"}:
        summary.not_found += 1
    elif result.status in {"error", "unsupported"}:
        summary.errors += 1
