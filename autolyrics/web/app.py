"""FastAPI application for drag-and-drop batch enrichment."""

from __future__ import annotations

import logging
import shutil
import tarfile
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from autolyrics.archives import (
    add_uploaded_file,
    create_output_archive,
    is_archive_name,
    UnsafeArchiveError,
)
from autolyrics.audio import is_audio_file
from autolyrics.config import settings
from autolyrics.job_store import Job, job_store
from autolyrics.models import ProcessingOptions
from autolyrics.processor import LyricsProcessor

LOGGER = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_PATH = BASE_DIR / "static" / "index.html"

app = FastAPI(
    title="AutoLyrics",
    version="2.2.0",
    description="Multi-source lyric discovery, metadata enrichment and verified audio tag writes.",
)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="autolyrics")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(TEMPLATE_PATH)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/jobs", status_code=202)
async def create_job(
    files: Annotated[list[UploadFile], File(description="Audio files or ZIP/TAR archives")],
    overwrite: Annotated[bool, Form()] = False,
    prefer_synced: Annotated[bool, Form()] = True,
    min_confidence: Annotated[float, Form()] = 86.0,
    skip_duplicates: Annotated[bool, Form()] = True,
    enrich_metadata: Annotated[bool, Form()] = True,
    deep_metadata: Annotated[bool, Form()] = False,
    normalize_existing_lyrics: Annotated[bool, Form()] = True,
) -> dict[str, str]:
    if not files:
        raise HTTPException(status_code=400, detail="Upload at least one audio file or archive.")
    if len(files) > settings.max_upload_files:
        raise HTTPException(status_code=413, detail="Too many uploaded files.")
    if not 50.0 <= min_confidence <= 100.0:
        raise HTTPException(status_code=422, detail="min_confidence must be between 50 and 100.")

    total_upload_bytes = 0
    for upload in files:
        upload.file.seek(0, 2)
        total_upload_bytes += upload.file.tell()
        upload.file.seek(0)
    if total_upload_bytes > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="The upload exceeds the configured size limit.")

    job_id = uuid.uuid4().hex
    workspace = settings.data_dir / "jobs" / job_id
    input_dir = workspace / "input"
    input_dir.mkdir(parents=True, exist_ok=True)

    extracted_count = 0
    extracted_bytes = 0
    try:
        for upload in files:
            if not upload.filename:
                raise UnsafeArchiveError("An uploaded file has no filename.")
            remaining = replace(
                settings,
                max_archive_files=max(1, settings.max_archive_files - extracted_count),
                max_extracted_bytes=max(1, settings.max_extracted_bytes - extracted_bytes),
                max_upload_bytes=settings.max_upload_bytes,
            )
            upload.file.seek(0, 2)
            uploaded_size = upload.file.tell()
            upload.file.seek(0)
            extracted_count += add_uploaded_file(
                upload.file,
                upload.filename,
                input_dir,
                remaining,
            )
            if extracted_count > settings.max_archive_files:
                raise UnsafeArchiveError("The upload contains too many files after extraction.")
            if is_archive_name(upload.filename):
                extracted_bytes = sum(
                    path.stat().st_size for path in input_dir.rglob("*") if path.is_file()
                )
            else:
                extracted_bytes += uploaded_size
            if extracted_bytes > settings.max_extracted_bytes:
                raise UnsafeArchiveError("The extracted upload exceeds the size limit.")
    except (UnsafeArchiveError, OSError, zipfile.BadZipFile, tarfile.TarError) as exc:
        shutil.rmtree(workspace, ignore_errors=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        for upload in files:
            await upload.close()

    job = Job(job_id=job_id, workspace=workspace)
    job_store.add(job)
    options = ProcessingOptions(
        overwrite=overwrite,
        prefer_synced=prefer_synced,
        min_confidence=min_confidence,
        skip_duplicates=skip_duplicates,
        enrich_metadata=enrich_metadata,
        deep_metadata=deep_metadata,
        normalize_existing_lyrics=normalize_existing_lyrics,
    )
    executor.submit(_run_job, job_id, workspace, options)
    return {"job_id": job_id, "status": "queued"}


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str) -> dict[str, object]:
    job = job_store.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job_store.as_dict(job)


@app.get("/api/jobs/{job_id}/download")
async def download_job(job_id: str) -> FileResponse:
    job = job_store.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    output_path = job.workspace / "result.zip"
    if job.status != "completed" or not output_path.is_file():
        raise HTTPException(status_code=409, detail="The result archive is not ready yet.")
    return FileResponse(
        output_path,
        media_type="application/zip",
        filename="autolyrics-result.zip",
    )


def _run_job(job_id: str, workspace: Path, options: ProcessingOptions) -> None:
    input_dir = workspace / "input"
    output_path = workspace / "result.zip"
    processor = LyricsProcessor(settings)
    try:
        audio_count = sum(
            1 for path in input_dir.rglob("*") if path.is_file() and is_audio_file(path)
        )
        job_store.update(
            job_id,
            status="running",
            phase="Reading audio metadata",
            total=audio_count,
        )
        summary = processor.process_directory(
            input_dir,
            options,
            progress_callback=lambda _index, _total, result: job_store.append_result(
                job_id, result
            ),
            job_id=job_id,
        )
        # The processing summary is also used to verify that all files reached a terminal state.
        if summary.processed_files != summary.total_audio_files:
            raise RuntimeError("Not all audio files reached a terminal processing state.")
        job_store.update(job_id, status="packaging", phase="Building result archive")
        create_output_archive(input_dir, output_path)
        job_store.update(job_id, status="completed", phase="Ready to download")
    except Exception as exc:
        LOGGER.exception("Job %s failed", job_id)
        job_store.update(
            job_id,
            status="failed",
            phase="Processing failed",
            error_message=f"{type(exc).__name__}: {exc}",
        )
    finally:
        processor.close()

