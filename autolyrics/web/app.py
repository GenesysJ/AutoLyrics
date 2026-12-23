"""Secure multi-user web application for AutoLyrics."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import secrets
import shutil
import tarfile
import threading
import uuid
import zipfile
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from dataclasses import replace
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from autolyrics.archives import (
    UnsafeArchiveError,
    add_uploaded_file,
    create_output_archive,
    is_archive_name,
)
from autolyrics.audio import is_audio_file, read_existing_lyrics, read_existing_synced_lyrics
from autolyrics.auth import (
    AuthStore,
    DuplicateUsernameError,
    User,
)
from autolyrics.config import settings
from autolyrics.dedup import DuplicateIndex
from autolyrics.job_store import Job, JobStore
from autolyrics.models import FileResult, ProcessingOptions
from autolyrics.processor import LyricsProcessor

LOGGER = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_PATH = BASE_DIR / "static" / "index.html"
SESSION_COOKIE_NAME = "autolyrics_session"
CSRF_COOKIE_NAME = "autolyrics_csrf"
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


class RequestBodyTooLarge(Exception):
    """Raised when an incoming upload exceeds the configured request-body limit."""


class StorageQuotaExceededError(ValueError):
    """Raised when an upload plus its output archive would exceed a storage quota."""


class UploadGate:
    """Bound concurrent multipart parsing and staging before request bodies are read."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._total = 0
        self._per_user: dict[str, int] = {}

    def acquire(self, user_id: str, *, max_total: int, max_per_user: int) -> str | None:
        with self._lock:
            user_count = self._per_user.get(user_id, 0)
            if user_count >= max_per_user:
                return "user"
            if self._total >= max_total:
                return "global"
            self._per_user[user_id] = user_count + 1
            self._total += 1
            return None

    def release(self, user_id: str) -> None:
        with self._lock:
            user_count = self._per_user.get(user_id, 0)
            if user_count <= 0:
                return
            if user_count == 1:
                del self._per_user[user_id]
            else:
                self._per_user[user_id] = user_count - 1
            self._total = max(0, self._total - 1)


class UploadBodyLimitMiddleware:
    """Enforce an actual streaming body limit, including chunked requests."""

    def __init__(self, app: ASGIApp, *, maximum_size: int) -> None:
        self.app = app
        self.maximum_size = maximum_size

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        request_path = str(scope.get("path", ""))
        if request_path == "/api/jobs":
            maximum_size = self.maximum_size
        elif request_path in {"/api/auth/login", "/api/auth/register"}:
            maximum_size = 16 * 1024
        else:
            await self.app(scope, receive, send)
            return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > maximum_size:
                    raise RequestBodyTooLarge
            return message

        try:
            await self.app(scope, limited_receive, send)
        except RequestBodyTooLarge:
            response = JSONResponse(
                status_code=413,
                content={"detail": "La taille de la requête dépasse la limite autorisée."},
            )
            _add_security_headers(response, request_path)
            await response(scope, receive, send)


def _add_security_headers(response: Response, request_path: str) -> Response:
    """Apply browser security and no-cache headers consistently, including errors."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; object-src 'none'; base-uri 'self'; "
        "frame-ancestors 'none'; form-action 'self'"
    )
    if request_path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    return response


app = FastAPI(
    title="AutoLyrics",
    version="2.4.0",
    description="Multi-user lyric discovery, metadata enrichment and verified audio tag writes.",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.add_middleware(
    UploadBodyLimitMiddleware,
    maximum_size=settings.max_upload_bytes + 16 * 1024 * 1024,
)

settings.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
os.chmod(settings.data_dir, 0o700)
auth_store = AuthStore(settings.data_dir / "accounts.sqlite3")
job_store = JobStore(settings.data_dir / "jobs.sqlite3")
_auth_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="autolyrics-auth")
upload_gate = UploadGate()
executor = ThreadPoolExecutor(
    max_workers=settings.max_concurrent_jobs,
    thread_name_prefix="autolyrics",
)

_library_enrichment_gate = threading.BoundedSemaphore(value=1)


class CredentialsPayload(BaseModel):
    """JSON payload for account registration and login."""

    username: str
    password: str


class LibraryEnrichmentPayload(BaseModel):
    """Relative path of a library file to enrich through the trusted local integration."""

    path: str


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _client_ip(request: Request) -> str:
    """Use the socket peer, not spoofable X-Forwarded-For data, as the rate-limit key."""
    return request.client.host if request.client is not None else "unknown"


def _rate_key(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _validate_username(username: str) -> str:
    normalized = username.strip()
    if not USERNAME_PATTERN.fullmatch(normalized):
        raise HTTPException(
            status_code=422,
            detail=(
                "Le nom d'utilisateur doit contenir 3 à 32 caractères : lettres, chiffres, "
                "point, tiret ou souligné."
            ),
        )
    return normalized


def _validate_password(password: str) -> None:
    if len(password) < 12:
        raise HTTPException(
            status_code=422,
            detail="Le mot de passe doit contenir au moins 12 caractères.",
        )
    if len(password) > 128 or len(password.encode("utf-8")) > 512:
        raise HTTPException(
            status_code=422,
            detail="Le mot de passe est trop long (128 caractères maximum).",
        )


def _validate_same_origin(request: Request) -> None:
    """Reject cross-origin account requests; allow HTTP only on local loopback hosts."""
    origin = request.headers.get("origin")
    if origin:
        parsed = urlsplit(origin)
        request_host = request.headers.get("host", "").casefold()
        if (
            not parsed.netloc
            or parsed.netloc.casefold() != request_host
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise HTTPException(status_code=403, detail="Origine de requête non autorisée.")
        if parsed.scheme not in {"http", "https"}:
            raise HTTPException(status_code=403, detail="Origine de requête non autorisée.")

        local_host = (parsed.hostname or "").casefold() in {"localhost", "127.0.0.1", "::1"}
        if (
            settings.cookie_secure
            and parsed.scheme != "https"
            and not (parsed.scheme == "http" and local_host)
        ):
            raise HTTPException(status_code=403, detail="Une connexion HTTPS est requise.")
    elif request.headers.get("sec-fetch-site", "").casefold() == "cross-site":
        raise HTTPException(status_code=403, detail="Origine de requête non autorisée.")


def _set_session_cookies(
    response: Response,
    session_token: str,
    csrf_token: str,
) -> None:
    lifetime = settings.session_lifetime_days * 24 * 60 * 60
    response.set_cookie(
        SESSION_COOKIE_NAME,
        session_token,
        max_age=lifetime,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE_NAME,
        csrf_token,
        max_age=lifetime,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def require_user(request: Request) -> User:
    """Authenticate an opaque cookie session and enforce CSRF on state changes."""
    session_token = request.cookies.get(SESSION_COOKIE_NAME)
    if not session_token:
        raise HTTPException(status_code=401, detail="Connecte-toi pour continuer.")

    session = auth_store.get_session(session_token)
    if session is None:
        raise HTTPException(status_code=401, detail="Session expirée. Reconnecte-toi.")

    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME, "")
        csrf_header = request.headers.get("x-csrf-token", "")
        if (
            not csrf_cookie
            or not csrf_header
            or not secrets.compare_digest(csrf_cookie, csrf_header)
            or not secrets.compare_digest(_token_hash(csrf_cookie), session.csrf_hash)
        ):
            raise HTTPException(status_code=403, detail="Jeton CSRF absent ou invalide.")

    return session.user


@app.middleware("http")
async def security_headers(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    # FastAPI resolves multipart bodies before endpoint dependencies. Authenticate and
    # validate CSRF here so anonymous clients cannot force large files to be spooled.
    upload_user_id: str | None = None
    if request.url.path == "/api/jobs" and request.method == "POST":
        session_token = request.cookies.get(SESSION_COOKIE_NAME)
        session = auth_store.get_session(session_token) if session_token else None
        if session is None:
            return _add_security_headers(
                JSONResponse(status_code=401, content={"detail": "Connecte-toi pour continuer."}),
                request.url.path,
            )

        csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME, "")
        csrf_header = request.headers.get("x-csrf-token", "")
        if (
            not csrf_cookie
            or not csrf_header
            or not secrets.compare_digest(csrf_cookie, csrf_header)
            or not secrets.compare_digest(_token_hash(csrf_cookie), session.csrf_hash)
        ):
            return _add_security_headers(
                JSONResponse(status_code=403, content={"detail": "Jeton CSRF absent ou invalide."}),
                request.url.path,
            )

        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                declared_size = int(content_length)
            except ValueError:
                return _add_security_headers(
                    JSONResponse(status_code=400, content={"detail": "Content-Length invalide."}),
                    request.url.path,
                )
            maximum_size = settings.max_upload_bytes + 16 * 1024 * 1024
            if declared_size > maximum_size:
                return _add_security_headers(
                    JSONResponse(
                        status_code=413,
                        content={"detail": "La taille de la requête dépasse la limite autorisée."},
                    ),
                    request.url.path,
                )

        upload_user_id = session.user.user_id
        gate_error = upload_gate.acquire(
            upload_user_id,
            max_total=settings.max_concurrent_uploads,
            max_per_user=settings.max_concurrent_uploads_per_user,
        )
        if gate_error == "user":
            return _add_security_headers(
                JSONResponse(
                    status_code=429,
                    content={"detail": "Un envoi est déjà en cours pour ce compte."},
                    headers={"Retry-After": "30"},
                ),
                request.url.path,
            )
        if gate_error == "global":
            return _add_security_headers(
                JSONResponse(
                    status_code=503,
                    content={"detail": "Le serveur reçoit déjà le nombre maximal d'envois."},
                    headers={"Retry-After": "30"},
                ),
                request.url.path,
            )

    try:
        response = await call_next(request)
        response = _add_security_headers(response, request.url.path)
        if settings.cookie_secure and request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response
    finally:
        if upload_user_id is not None:
            upload_gate.release(upload_user_id)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(TEMPLATE_PATH)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


def _require_library_integration(request: Request) -> None:
    """Authenticate the internal Music Hub client with a high-entropy shared secret."""
    expected = os.getenv("INTEGRATION_API_TOKEN", "").strip()
    if not expected:
        raise HTTPException(status_code=404, detail="Intégration désactivée.")
    if len(expected) < 32:
        LOGGER.error("INTEGRATION_API_TOKEN must contain at least 32 characters.")
        raise HTTPException(status_code=503, detail="Intégration mal configurée.")

    scheme, separator, supplied = request.headers.get("authorization", "").partition(" ")
    if (
        not separator
        or scheme.casefold() != "bearer"
        or not supplied
        or not secrets.compare_digest(supplied, expected)
    ):
        raise HTTPException(status_code=401, detail="Authentification invalide.")


def _resolve_library_track(relative_path: str) -> Path:
    """Resolve a file strictly inside the configured library; reject traversal and symlinks."""
    configured_root = os.getenv("INTEGRATION_LIBRARY_ROOT", "").strip()
    if not configured_root:
        raise HTTPException(status_code=503, detail="Bibliothèque non configurée.")

    try:
        root = Path(configured_root).resolve(strict=True)
    except OSError as exc:
        raise HTTPException(status_code=503, detail="Bibliothèque indisponible.") from exc
    if not root.is_dir():
        raise HTTPException(status_code=503, detail="Bibliothèque indisponible.")

    if not relative_path or "\\" in relative_path or "\x00" in relative_path:
        raise HTTPException(status_code=422, detail="Chemin de fichier invalide.")
    relative = PurePosixPath(relative_path)
    if (
        relative.is_absolute()
        or not relative.parts
        or any(part in {".", ".."} for part in relative.parts)
    ):
        raise HTTPException(status_code=422, detail="Chemin de fichier invalide.")

    candidate = root
    for part in relative.parts:
        candidate = candidate / part
        if candidate.is_symlink():
            raise HTTPException(
                status_code=422,
                detail="Les liens symboliques ne sont pas acceptés.",
            )

    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Fichier introuvable.") from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail="Fichier inaccessible.") from exc

    if not resolved.is_relative_to(root):
        raise HTTPException(status_code=403, detail="Chemin en dehors de la bibliothèque.")
    if not resolved.is_file():
        raise HTTPException(status_code=422, detail="Le chemin ne désigne pas un fichier.")
    if not is_audio_file(resolved):
        raise HTTPException(status_code=415, detail="Format audio non pris en charge.")

    try:
        if resolved.stat().st_size > settings.max_upload_bytes:
            raise HTTPException(status_code=413, detail="Fichier trop volumineux.")
    except OSError as exc:
        raise HTTPException(status_code=400, detail="Fichier inaccessible.") from exc

    return resolved


@app.post("/api/v1/library/enrich")
def enrich_library_track(
    payload: LibraryEnrichmentPayload,
    request: Request,
) -> dict[str, object]:
    """Add verified lyrics to one library file without returning the lyrics themselves."""
    _require_library_integration(request)
    track_path = _resolve_library_track(payload.path)

    if not _library_enrichment_gate.acquire(blocking=False):
        raise HTTPException(
            status_code=429,
            detail="Un autre fichier est déjà en cours de traitement.",
            headers={"Retry-After": "5"},
        )

    processor: LyricsProcessor | None = None
    try:
        existing_plain = read_existing_lyrics(track_path)
        existing_synced = read_existing_synced_lyrics(track_path)
        if existing_plain.strip() or existing_synced.strip():
            return {
                "path": payload.path,
                "status": "already_has_lyrics",
                "message": "Le fichier contient déjà des paroles. Il est resté inchangé.",
                "verification_passed": True,
            }

        processor = LyricsProcessor(settings)
        result = processor.process_file(
            track_path,
            ProcessingOptions(
                overwrite=False,
                prefer_synced=True,
                min_confidence=86.0,
                skip_duplicates=False,
                enrich_metadata=True,
                deep_metadata=False,
                normalize_existing_lyrics=True,
            ),
            job_id=f"library-{uuid.uuid4().hex}",
        )
        return {
            "path": payload.path,
            "status": result.status,
            "message": result.message,
            "source": result.source,
            "confidence": result.confidence,
            "matched_title": result.matched_title,
            "matched_artist": result.matched_artist,
            "verification_passed": result.verification_passed,
        }
    finally:
        if processor is not None:
            processor.close()
        _library_enrichment_gate.release()


@app.post("/api/auth/register", status_code=201)
async def register(
    payload: CredentialsPayload,
    request: Request,
    response: Response,
) -> dict[str, object]:
    _validate_same_origin(request)
    if not settings.allow_registration:
        raise HTTPException(status_code=403, detail="La création de comptes est désactivée.")
    username = _validate_username(payload.username)
    _validate_password(payload.password)

    ip_key = _rate_key("register", _client_ip(request))
    if auth_store.consume_rate_limit(ip_key, maximum=5, window_seconds=3600) == 0:
        raise HTTPException(
            status_code=429,
            detail="Trop de créations de comptes. Réessaie plus tard.",
        )

    try:
        user = await asyncio.get_running_loop().run_in_executor(
            _auth_executor,
            auth_store.create_user,
            username,
            payload.password,
        )
    except DuplicateUsernameError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    previous_token = request.cookies.get(SESSION_COOKIE_NAME)
    if previous_token:
        await asyncio.to_thread(auth_store.delete_session, previous_token)
    session_token, csrf_token = auth_store.create_session(
        user.user_id,
        settings.session_lifetime_days,
    )
    _set_session_cookies(response, session_token, csrf_token)
    return {"user": {"id": user.user_id, "username": user.username, "created_at": user.created_at}}


@app.post("/api/auth/login")
async def login(
    payload: CredentialsPayload,
    request: Request,
    response: Response,
) -> dict[str, object]:
    _validate_same_origin(request)
    username = payload.username.strip()
    if len(username) > 32 or not username:
        raise HTTPException(status_code=401, detail="Identifiants invalides.")
    _validate_password(payload.password)

    ip = _client_ip(request)
    ip_key = _rate_key("login-ip", ip)
    identity_key = _rate_key("login-user", ip, username.casefold())
    ip_remaining, identity_remaining = await asyncio.gather(
        asyncio.to_thread(
            auth_store.consume_rate_limit,
            ip_key,
            maximum=30,
            window_seconds=900,
        ),
        asyncio.to_thread(
            auth_store.consume_rate_limit,
            identity_key,
            maximum=8,
            window_seconds=900,
        ),
    )
    if ip_remaining == 0 or identity_remaining == 0:
        raise HTTPException(
            status_code=429,
            detail="Trop de tentatives de connexion. Réessaie dans 15 minutes.",
            headers={"Retry-After": "900"},
        )

    user = await asyncio.get_running_loop().run_in_executor(
        _auth_executor,
        auth_store.verify_user,
        username,
        payload.password,
    )
    if user is None:
        raise HTTPException(status_code=401, detail="Identifiants invalides.")

    await asyncio.gather(
        asyncio.to_thread(auth_store.clear_rate_limit, ip_key),
        asyncio.to_thread(auth_store.clear_rate_limit, identity_key),
    )
    previous_token = request.cookies.get(SESSION_COOKIE_NAME)
    if previous_token:
        await asyncio.to_thread(auth_store.delete_session, previous_token)
    session_token, csrf_token = auth_store.create_session(
        user.user_id,
        settings.session_lifetime_days,
    )
    _set_session_cookies(response, session_token, csrf_token)
    return {"user": {"id": user.user_id, "username": user.username, "created_at": user.created_at}}


@app.get("/api/auth/me")
async def current_account(user: Annotated[User, Depends(require_user)]) -> dict[str, object]:
    return {"user": {"id": user.user_id, "username": user.username, "created_at": user.created_at}}


@app.post("/api/auth/logout")
async def logout(
    request: Request,
    response: Response,
    user: Annotated[User, Depends(require_user)],
) -> dict[str, str]:
    del user
    session_token = request.cookies.get(SESSION_COOKIE_NAME)
    if session_token:
        auth_store.delete_session(session_token)
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    response.delete_cookie(
        CSRF_COOKIE_NAME,
        path="/",
        secure=settings.cookie_secure,
        httponly=False,
        samesite="lax",
    )
    return {"status": "ok"}


@app.get("/api/jobs")
async def list_jobs(
    user: Annotated[User, Depends(require_user)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, object]:
    jobs = job_store.list_for_user(user.user_id, limit=limit)
    return {"jobs": [job_store.as_dict(job, include_results=False) for job in jobs]}


def _sum_upload_sizes(files: list[UploadFile]) -> int:
    total = 0
    for upload in files:
        upload.file.seek(0, 2)
        total += upload.file.tell()
        upload.file.seek(0)
    return total


def _directory_size(directory: Path) -> int:
    """Return the size of regular files without following symbolic links."""
    total = 0
    if not directory.exists():
        return total
    for path in directory.rglob("*"):
        try:
            if path.is_file() and not path.is_symlink():
                total += path.stat().st_size
        except OSError:
            LOGGER.exception("Unable to inspect storage entry %s", path)
            raise
    return total


def _check_storage_capacity(user_data_dir: Path, users_root: Path, input_dir: Path) -> None:
    """Reserve enough room for both staged input and the final ZIP archive."""
    user_bytes = _directory_size(user_data_dir)
    total_bytes = _directory_size(users_root)
    input_bytes = _directory_size(input_dir)
    # Deflate output can be slightly larger than incompressible input. Reserve a
    # small margin so a job does not fill the volume while its result ZIP is written.
    archive_reserve = input_bytes + max(16 * 1024**2, input_bytes // 100)
    if user_bytes + archive_reserve > settings.max_user_storage_bytes:
        raise StorageQuotaExceededError(
            "Le stockage de ce compte est plein. Supprime les anciens traitements "
            "ou attends leur expiration après 10 jours."
        )
    if total_bytes + archive_reserve > settings.max_total_storage_bytes:
        raise StorageQuotaExceededError(
            "Le stockage AutoLyrics du NAS est plein. "
            "Réessaie après la purge des anciens traitements."
        )


def _stage_uploads(files: list[UploadFile], input_dir: Path) -> None:
    """Extract uploaded files away from the ASGI event loop."""
    extracted_count = 0
    extracted_bytes = 0
    for upload in files:
        if not upload.filename:
            raise UnsafeArchiveError("Un fichier envoyé n'a pas de nom.")
        remaining = replace(
            settings,
            max_archive_files=max(1, settings.max_archive_files - extracted_count),
            max_extracted_bytes=max(1, settings.max_extracted_bytes - extracted_bytes),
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
            raise UnsafeArchiveError("L'archive contient trop de fichiers.")
        if is_archive_name(upload.filename):
            extracted_bytes = sum(
                path.stat().st_size for path in input_dir.rglob("*") if path.is_file()
            )
        else:
            extracted_bytes += uploaded_size
        if extracted_bytes > settings.max_extracted_bytes:
            raise UnsafeArchiveError("La taille décompressée dépasse la limite autorisée.")


@app.post("/api/jobs", status_code=202)
async def create_job(
    user: Annotated[User, Depends(require_user)],
    files: Annotated[list[UploadFile], File(description="Fichiers audio ou archives ZIP/TAR")],
    overwrite: Annotated[bool, Form()] = False,
    prefer_synced: Annotated[bool, Form()] = True,
    min_confidence: Annotated[float, Form()] = 86.0,
    skip_duplicates: Annotated[bool, Form()] = True,
    enrich_metadata: Annotated[bool, Form()] = True,
    deep_metadata: Annotated[bool, Form()] = False,
    normalize_existing_lyrics: Annotated[bool, Form()] = True,
) -> dict[str, str]:
    if not files:
        raise HTTPException(
            status_code=400,
            detail="Ajoute au moins un fichier audio ou une archive.",
        )
    if len(files) > settings.max_upload_files:
        raise HTTPException(status_code=413, detail="Trop de fichiers envoyés.")
    if not 50.0 <= min_confidence <= 100.0:
        raise HTTPException(
            status_code=422,
            detail="La confiance minimale doit être comprise entre 50 et 100.",
        )

    await asyncio.to_thread(cleanup_expired_data)

    total_upload_bytes = await asyncio.to_thread(
        _sum_upload_sizes,
        files,
    )
    if total_upload_bytes > settings.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail="La taille totale de l'envoi dépasse la limite autorisée.",
        )

    reservation_error = job_store.reserve_slot(
        user.user_id,
        max_per_user=settings.max_active_jobs_per_user,
        max_total=settings.max_pending_jobs,
    )
    if reservation_error is not None:
        if reservation_error == "user":
            raise HTTPException(
                status_code=429,
                detail="Tu as déjà atteint le nombre maximal de traitements simultanés.",
            )
        raise HTTPException(
            status_code=503,
            detail="Le serveur a trop de traitements en attente. Réessaie dans quelques minutes.",
        )

    job_id = uuid.uuid4().hex
    users_root = settings.data_dir / "users"
    user_data_dir = users_root / user.user_id
    jobs_root = user_data_dir / "jobs"
    workspace = jobs_root / job_id
    input_dir = workspace / "input"
    try:
        users_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        user_data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        jobs_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(users_root, 0o700)
        workspace.mkdir(mode=0o700)
        input_dir.mkdir(mode=0o700)
        os.chmod(user_data_dir, 0o700)
        os.chmod(jobs_root, 0o700)
        os.chmod(workspace, 0o700)
        os.chmod(input_dir, 0o700)
        await asyncio.to_thread(_stage_uploads, files, input_dir)
        await asyncio.to_thread(
            _check_storage_capacity,
            user_data_dir,
            users_root,
            input_dir,
        )
    except StorageQuotaExceededError as exc:
        await asyncio.to_thread(shutil.rmtree, workspace, ignore_errors=True)
        raise HTTPException(status_code=507, detail=str(exc)) from exc
    except (UnsafeArchiveError, OSError, ValueError, zipfile.BadZipFile, tarfile.TarError) as exc:
        await asyncio.to_thread(shutil.rmtree, workspace, ignore_errors=True)
        job_store.release_slot(user.user_id)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        for upload in files:
            await upload.close()

    created_at = datetime.now(UTC)
    date_part = created_at.strftime("%Y%m%d_%H%M%S")
    safe_username = re.sub(r"[^a-z0-9_-]+", "_", user.username.casefold()).strip("_")[:24] or "user"
    output_filename = f"{safe_username}_{date_part}_{job_id[:8]}.zip"
    job = Job(
        job_id=job_id,
        workspace=workspace,
        user_id=user.user_id,
        output_filename=output_filename,
        created_at=created_at.isoformat(),
    )
    options = ProcessingOptions(
        overwrite=overwrite,
        prefer_synced=prefer_synced,
        min_confidence=min_confidence,
        skip_duplicates=skip_duplicates,
        enrich_metadata=enrich_metadata,
        deep_metadata=deep_metadata,
        normalize_existing_lyrics=normalize_existing_lyrics,
    )
    try:
        job_store.add(job)
        executor.submit(
            _run_job,
            job_id,
            user.user_id,
            user_data_dir,
            workspace,
            output_filename,
            options,
        )
    except Exception as exc:
        job_store.update(
            job_id,
            status="failed",
            phase="Server unavailable",
            error_message="Le serveur n'a pas pu démarrer le traitement.",
        )
        shutil.rmtree(workspace, ignore_errors=True)
        raise HTTPException(
            status_code=503,
            detail="Le serveur ne peut pas démarrer le traitement.",
        ) from exc
    finally:
        job_store.release_slot(user.user_id)

    return {"job_id": job_id, "status": "queued"}


@app.get("/api/jobs/{job_id}")
async def get_job(
    job_id: str,
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    job = job_store.get(job_id, user.user_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Traitement introuvable.")
    return job_store.as_dict(job, include_results=False)


@app.get("/api/jobs/{job_id}/results")
async def get_job_results(
    job_id: str,
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    job = job_store.get(job_id, user.user_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Traitement introuvable.")
    return {"results": job_store.as_dict(job)["results"]}


@app.get("/api/jobs/{job_id}/download")
async def download_job(
    job_id: str,
    user: Annotated[User, Depends(require_user)],
) -> FileResponse:
    job = job_store.get(job_id, user.user_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Traitement introuvable.")
    if job.status != "completed" or not job.output_filename:
        raise HTTPException(status_code=409, detail="L'archive n'est pas encore prête.")
    output_path = job.workspace / job.output_filename
    if not output_path.is_file():
        raise HTTPException(status_code=404, detail="Cette archive a expiré ou a été supprimée.")
    return FileResponse(
        output_path,
        media_type="application/zip",
        filename=job.output_filename,
    )


def _run_job(
    job_id: str,
    user_id: str,
    user_data_dir: Path,
    workspace: Path,
    output_filename: str,
    options: ProcessingOptions,
) -> None:
    input_dir = workspace / "input"
    output_path = workspace / output_filename
    processor: LyricsProcessor | None = None
    try:
        user_settings = replace(settings, data_dir=user_data_dir)
        processor = LyricsProcessor(user_settings)
        audio_count = sum(
            1 for path in input_dir.rglob("*") if path.is_file() and is_audio_file(path)
        )
        job_store.update(
            job_id,
            status="running",
            phase="Lecture des métadonnées audio",
            total=audio_count,
        )

        def record_progress(_index: int, _total: int, result: FileResult) -> None:
            if not job_store.append_result(job_id, result):
                raise RuntimeError("Ce traitement a expiré et ses données ont été supprimées.")

        summary = processor.process_directory(
            input_dir,
            options,
            progress_callback=record_progress,
            job_id=job_id,
        )
        if job_store.get(job_id, user_id) is None:
            return
        if summary.processed_files != summary.total_audio_files:
            raise RuntimeError("Not all audio files reached a terminal processing state.")
        job_store.update(job_id, status="packaging", phase="Création de l'archive ZIP")
        if job_store.get(job_id, user_id) is None:
            return
        create_output_archive(input_dir, output_path)
        job_store.update(job_id, status="completed", phase="Prêt à télécharger")
    except Exception:
        LOGGER.exception("Job %s for account %s failed", job_id, user_id)
        job_store.update(
            job_id,
            status="failed",
            phase="Échec du traitement",
            error_message=(
                "Le traitement a échoué. Les fichiers envoyés sont conservés "
                "dans le délai de rétention."
            ),
        )
    finally:
        if processor is not None:
            processor.close()


def cleanup_legacy_shared_index() -> None:
    """Remove the pre-multi-user global index, which contains shared absolute paths."""
    legacy_index = settings.data_dir / "duplicates.sqlite3"
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(f"{legacy_index}{suffix}")
        try:
            candidate.unlink(missing_ok=True)
        except OSError:
            LOGGER.exception("Unable to remove the legacy shared duplicate index")


def _cleanup_temporary_uploads(cutoff: datetime) -> None:
    """Remove stale multipart spool files only from a temp directory inside DATA_DIR."""
    configured_tmp = Path(os.getenv("TMPDIR", "/tmp")).expanduser()
    try:
        data_root = settings.data_dir.resolve()
        temp_root = configured_tmp.resolve()
        if data_root not in temp_root.parents:
            return
        temp_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(temp_root, 0o700)
        for item in temp_root.iterdir():
            try:
                modified_at = datetime.fromtimestamp(item.lstat().st_mtime, UTC)
                if modified_at >= cutoff:
                    continue
                if item.is_dir() and not item.is_symlink():
                    shutil.rmtree(item, ignore_errors=True)
                else:
                    item.unlink(missing_ok=True)
            except OSError:
                LOGGER.exception("Unable to remove stale temporary upload %s", item)
    except OSError:
        LOGGER.exception("Unable to inspect the temporary upload directory %s", configured_tmp)


def cleanup_expired_data() -> None:
    """Apply ten-day expiry to job data, session rows, temp files and duplicate paths."""
    job_store.prune(
        keep_days=settings.job_retention_days,
        max_jobs_per_user=settings.max_stored_jobs_per_user,
    )
    auth_store.cleanup_expired()
    cutoff = datetime.now(UTC) - timedelta(days=settings.job_retention_days)
    _cleanup_temporary_uploads(cutoff)

    # The single-user release kept workspaces directly under DATA_DIR/jobs.
    # Retain them only until their ten-day expiry after upgrading to multi-user storage.
    legacy_jobs_root = settings.data_dir / "jobs"
    if legacy_jobs_root.is_dir():
        for item in legacy_jobs_root.iterdir():
            try:
                modified_at = datetime.fromtimestamp(item.lstat().st_mtime, UTC)
                if modified_at >= cutoff:
                    continue
                if item.is_dir() and not item.is_symlink():
                    shutil.rmtree(item, ignore_errors=True)
                else:
                    item.unlink(missing_ok=True)
            except OSError:
                LOGGER.exception("Unable to remove expired legacy workspace %s", item)

    for user in auth_store.list_users():
        user_root = settings.data_dir / "users" / user.user_id
        index_path = user_root / "duplicates.sqlite3"
        if index_path.is_file():
            try:
                DuplicateIndex(index_path).prune(keep_days=settings.job_retention_days)
            except Exception:
                LOGGER.exception("Unable to prune duplicate index for account %s", user.user_id)

        jobs_root = user_root / "jobs"
        if jobs_root.is_dir():
            known_ids = {job.job_id for job in job_store.list_for_user(user.user_id, limit=100_000)}
            for directory in jobs_root.iterdir():
                if not directory.is_dir() or directory.name in known_ids:
                    continue
                try:
                    modified_at = datetime.fromtimestamp(directory.stat().st_mtime, UTC)
                    if modified_at < cutoff:
                        shutil.rmtree(directory, ignore_errors=True)
                except OSError:
                    LOGGER.exception("Unable to remove orphaned job directory %s", directory)


def _retention_worker(stop: threading.Event) -> None:
    while not stop.wait(300):
        try:
            cleanup_expired_data()
        except Exception:
            LOGGER.exception("Scheduled retention cleanup failed")


# Remove the old cross-account index from the single-user version, then apply retention.
try:
    cleanup_legacy_shared_index()
    cleanup_expired_data()
    for account in auth_store.list_users():
        index_path = settings.data_dir / "users" / account.user_id / "duplicates.sqlite3"
        if index_path.is_file():
            DuplicateIndex(index_path).clear_pending()
except Exception:
    LOGGER.exception("Initial retention cleanup failed")

_retention_stop = threading.Event()
_retention_thread = threading.Thread(
    target=_retention_worker,
    args=(_retention_stop,),
    name="autolyrics-retention",
    daemon=True,
)
_retention_thread.start()
