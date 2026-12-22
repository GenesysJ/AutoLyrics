"""Safe extraction and output packaging for uploaded files and archives."""

from __future__ import annotations

import shutil
import stat
import tarfile
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import BinaryIO

from autolyrics.config import Settings

ARCHIVE_SUFFIXES = (
    ".tar.gz",
    ".tar.bz2",
    ".tar.xz",
    ".tbz2",
    ".tgz",
    ".txz",
    ".zip",
    ".tar",
)
CHUNK_SIZE = 1024 * 1024
MAX_COMPRESSION_RATIO = 250


class UnsafeArchiveError(ValueError):
    """Raised when an archive contains unsafe paths or exceeds configured limits."""


def is_archive_name(name: str) -> bool:
    """Return whether a filename has a supported archive suffix."""
    lowered = name.casefold()
    return any(lowered.endswith(suffix) for suffix in ARCHIVE_SUFFIXES)


def safe_relative_path(raw_name: str) -> Path:
    """Convert an untrusted archive/upload path into a safe relative path."""
    if "\x00" in raw_name or any(ord(character) < 32 for character in raw_name):
        raise UnsafeArchiveError("Archive paths must not contain control characters.")
    normalized = raw_name.replace("\\", "/")
    posix_path = PurePosixPath(normalized)
    windows_path = PureWindowsPath(raw_name)
    if posix_path.is_absolute() or windows_path.is_absolute() or windows_path.drive:
        raise UnsafeArchiveError(f"Absolute archive path rejected: {raw_name!r}")
    parts = tuple(part for part in posix_path.parts if part not in {"", "."})
    if any(part == ".." for part in parts):
        raise UnsafeArchiveError(f"Unsafe archive path rejected: {raw_name!r}")
    if not parts:
        if normalized in {".", "./"}:
            return Path(".")
        raise UnsafeArchiveError(f"Unsafe archive path rejected: {raw_name!r}")
    return Path(*parts)


def unique_destination(root: Path, relative_path: Path) -> Path:
    """Avoid overwriting a file when archives contain duplicate member names."""
    target = root / relative_path
    if not target.exists():
        return target
    counter = 2
    while True:
        candidate = target.with_name(f"{target.stem} ({counter}){target.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def extract_archive(archive_path: Path, destination: Path, settings: Settings) -> int:
    """Extract a ZIP or TAR archive without path traversal, links or resource bombs."""
    destination.mkdir(parents=True, exist_ok=True)
    if zipfile.is_zipfile(archive_path):
        return _extract_zip(archive_path, destination, settings)
    if tarfile.is_tarfile(archive_path):
        return _extract_tar(archive_path, destination, settings)
    raise UnsafeArchiveError(f"Unsupported or invalid archive: {archive_path.name}")


def _extract_zip(archive_path: Path, destination: Path, settings: Settings) -> int:
    extracted_files = 0
    extracted_bytes = 0
    with zipfile.ZipFile(archive_path) as archive:
        members = archive.infolist()
        _check_member_count(len(members), settings)
        for member in members:
            relative = safe_relative_path(member.filename)
            mode = (member.external_attr >> 16) & 0xFFFF
            file_type = stat.S_IFMT(mode)
            if stat.S_ISLNK(mode) or file_type not in {0, stat.S_IFREG, stat.S_IFDIR}:
                raise UnsafeArchiveError(
                    f"Links and special files are not allowed: {member.filename}"
                )
            if member.is_dir():
                (destination / relative).mkdir(parents=True, exist_ok=True)
                continue
            if file_type == stat.S_IFDIR:
                raise UnsafeArchiveError(
                    f"ZIP directory entry has no directory suffix: {member.filename}"
                )
            if member.flag_bits & 0x1:
                raise UnsafeArchiveError(
                    f"Encrypted ZIP members are not supported: {member.filename}"
                )
            extracted_bytes += member.file_size
            extracted_files += 1
            _check_extracted_limits(extracted_files, extracted_bytes, settings)
            if member.file_size > 10 * 1024**2:
                if member.compress_size <= 0:
                    raise UnsafeArchiveError(
                        f"Suspicious compression ratio in {member.filename}"
                    )
                ratio = member.file_size / member.compress_size
                if ratio > MAX_COMPRESSION_RATIO:
                    raise UnsafeArchiveError(
                        f"Suspicious compression ratio in {member.filename}"
                    )
            target = unique_destination(destination, relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member, "r") as source, target.open("wb") as output:
                shutil.copyfileobj(source, output, length=CHUNK_SIZE)
    return extracted_files


def _extract_tar(archive_path: Path, destination: Path, settings: Settings) -> int:
    extracted_files = 0
    extracted_bytes = 0
    with tarfile.open(archive_path, mode="r:*") as archive:
        members = archive.getmembers()
        _check_member_count(len(members), settings)
        for member in members:
            relative = safe_relative_path(member.name)
            if member.isdir():
                (destination / relative).mkdir(parents=True, exist_ok=True)
                continue
            if not member.isfile():
                raise UnsafeArchiveError(f"Links and special files are not allowed: {member.name}")
            extracted_files += 1
            extracted_bytes += member.size
            _check_extracted_limits(extracted_files, extracted_bytes, settings)
            source = archive.extractfile(member)
            if source is None:
                raise UnsafeArchiveError(f"Unable to read archive member: {member.name}")
            target = unique_destination(destination, relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            with source, target.open("wb") as output:
                shutil.copyfileobj(source, output, length=CHUNK_SIZE)
    return extracted_files


def _check_member_count(count: int, settings: Settings) -> None:
    if count > settings.max_archive_files:
        raise UnsafeArchiveError(
            f"Archive contains {count} entries; limit is {settings.max_archive_files}."
        )


def _check_extracted_limits(count: int, total_bytes: int, settings: Settings) -> None:
    if count > settings.max_archive_files:
        raise UnsafeArchiveError("Archive contains too many files.")
    if total_bytes > settings.max_extracted_bytes:
        raise UnsafeArchiveError("Archive exceeds the configured extracted-size limit.")


def add_uploaded_file(
    source: BinaryIO,
    original_name: str,
    destination: Path,
    settings: Settings,
) -> int:
    """Save one regular uploaded file and expand it when it is a supported archive."""
    relative = safe_relative_path(original_name)
    staged_path = unique_destination(destination, relative)
    staged_path.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with staged_path.open("wb") as output:
        while chunk := source.read(CHUNK_SIZE):
            written += len(chunk)
            if written > settings.max_upload_bytes:
                raise UnsafeArchiveError("An uploaded file exceeds the configured size limit.")
            output.write(chunk)

    if not is_archive_name(original_name):
        return 1

    archive_target = destination / f".upload-{staged_path.name}"
    shutil.move(staged_path, archive_target)
    try:
        return extract_archive(archive_target, destination, settings)
    finally:
        archive_target.unlink(missing_ok=True)


def create_output_archive(source_dir: Path, output_path: Path) -> None:
    """Package the complete processed tree, including files with no lyric match."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(
        output_path,
        "w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=1,
    ) as archive:
        for path in sorted(source_dir.rglob("*"), key=lambda item: str(item).casefold()):
            if path.is_file():
                archive.write(path, arcname=path.relative_to(source_dir).as_posix())
