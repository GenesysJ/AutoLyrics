import asyncio
import os
import time
import zipfile
from dataclasses import replace
from io import BytesIO

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

import autolyrics.web.app as web_app
from autolyrics.auth import AuthStore
from autolyrics.job_store import JobStore
from autolyrics.web.app import UploadBodyLimitMiddleware, UploadGate


def _configure_test_storage(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        web_app,
        "settings",
        replace(web_app.settings, data_dir=tmp_path, cookie_secure=False, allow_registration=True),
    )
    monkeypatch.setattr(web_app, "auth_store", AuthStore(tmp_path / "accounts.sqlite3"))
    monkeypatch.setattr(web_app, "job_store", JobStore(tmp_path / "jobs.sqlite3"))


def _register(client: TestClient, username: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/register",
        json={"username": username, "password": "correct-horse-battery"},
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 201, response.text
    return response.json()["user"]


def _csrf(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("autolyrics_csrf", "")}


def test_login_page_is_public_but_job_api_requires_an_account() -> None:
    client = TestClient(web_app.app)

    home = client.get("/")
    status = client.get("/api/jobs")

    assert home.status_code == 200
    assert "auth-panel" in home.text
    assert status.status_code == 401


def test_registration_hashes_password_and_sets_secure_session_cookies(
    tmp_path, monkeypatch
) -> None:
    _configure_test_storage(tmp_path, monkeypatch)
    client = TestClient(web_app.app)

    user = _register(client, "alice")

    with web_app.auth_store._connection() as connection:
        row = connection.execute(
            "SELECT password_hash FROM users WHERE user_id = ?",
            (user["id"],),
        ).fetchone()

    assert row is not None
    assert row["password_hash"].startswith("$argon2id$")
    assert row["password_hash"] != "correct-horse-battery"
    assert client.cookies.get("autolyrics_session")
    assert client.cookies.get("autolyrics_csrf")
    assert client.get("/api/auth/me").json()["user"]["username"] == "alice"


def test_login_logout_and_csrf_protection(tmp_path, monkeypatch) -> None:
    _configure_test_storage(tmp_path, monkeypatch)
    client = TestClient(web_app.app)
    _register(client, "alice")
    client.post("/api/auth/logout", headers=_csrf(client))
    assert client.get("/api/auth/me").status_code == 401

    login = client.post(
        "/api/auth/login",
        json={"username": "ALICE", "password": "correct-horse-battery"},
        headers={"Origin": "http://testserver"},
    )
    assert login.status_code == 200
    assert client.get("/api/auth/me").status_code == 200

    denied = client.post(
        "/api/jobs",
        files=[("files", ("notes.txt", b"private", "text/plain"))],
    )
    assert denied.status_code == 403

    logout = client.post("/api/auth/logout", headers=_csrf(client))
    assert logout.status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_upload_download_and_job_history_are_persistent_for_owner(tmp_path, monkeypatch) -> None:
    _configure_test_storage(tmp_path, monkeypatch)
    client = TestClient(web_app.app)
    _register(client, "alice")

    response = client.post(
        "/api/jobs",
        files=[("files", ("notes.txt", b"keep this file", "text/plain"))],
        headers=_csrf(client),
    )
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]

    payload = None
    for _ in range(150):
        status_response = client.get(f"/api/jobs/{job_id}")
        assert status_response.status_code == 200
        payload = status_response.json()
        if payload["status"] in {"completed", "failed"}:
            break
        time.sleep(0.02)

    assert payload is not None
    assert payload["status"] == "completed"
    assert "results" not in payload
    history = client.get("/api/jobs")
    assert history.status_code == 200
    assert history.json()["jobs"][0]["job_id"] == job_id

    result = client.get(f"/api/jobs/{job_id}/download")
    assert result.status_code == 200
    disposition = result.headers["content-disposition"]
    assert "alice_" in disposition
    assert ".zip" in disposition
    with zipfile.ZipFile(BytesIO(result.content)) as archive:
        assert archive.read("notes.txt") == b"keep this file"

    results = client.get(f"/api/jobs/{job_id}/results")
    assert results.status_code == 200
    assert results.json()["results"] == []


def test_users_cannot_view_or_download_each_others_jobs(tmp_path, monkeypatch) -> None:
    _configure_test_storage(tmp_path, monkeypatch)
    alice = TestClient(web_app.app)
    bob = TestClient(web_app.app)
    _register(alice, "alice")
    _register(bob, "bob")

    response = alice.post(
        "/api/jobs",
        files=[("files", ("private.txt", b"alice data", "text/plain"))],
        headers=_csrf(alice),
    )
    assert response.status_code == 202
    job_id = response.json()["job_id"]

    assert bob.get(f"/api/jobs/{job_id}").status_code == 404
    assert bob.get(f"/api/jobs/{job_id}/results").status_code == 404
    assert bob.get(f"/api/jobs/{job_id}/download").status_code == 404


def test_upload_rejects_zip_slip_for_authenticated_user(tmp_path, monkeypatch) -> None:
    _configure_test_storage(tmp_path, monkeypatch)
    client = TestClient(web_app.app)
    _register(client, "alice")
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("../../outside.txt", b"bad")

    response = client.post(
        "/api/jobs",
        files=[("files", ("malicious.zip", buffer.getvalue(), "application/zip"))],
        headers=_csrf(client),
    )
    assert response.status_code == 400
    assert not (tmp_path / "outside.txt").exists()


def test_registration_can_be_disabled_and_cross_origin_is_rejected(tmp_path, monkeypatch) -> None:
    _configure_test_storage(tmp_path, monkeypatch)
    monkeypatch.setattr(web_app, "settings", replace(web_app.settings, allow_registration=False))
    client = TestClient(web_app.app)

    disabled = client.post(
        "/api/auth/register",
        json={"username": "alice", "password": "correct-horse-battery"},
        headers={"Origin": "http://testserver"},
    )
    assert disabled.status_code == 403

    monkeypatch.setattr(web_app, "settings", replace(web_app.settings, allow_registration=True))
    cross_origin = client.post(
        "/api/auth/register",
        json={"username": "alice", "password": "correct-horse-battery"},
        headers={"Origin": "https://attacker.example"},
    )
    assert cross_origin.status_code == 403


def test_upload_gate_limits_concurrent_uploads_per_user_and_globally() -> None:
    gate = UploadGate()
    assert gate.acquire("alice", max_total=2, max_per_user=1) is None
    assert gate.acquire("alice", max_total=2, max_per_user=1) == "user"
    assert gate.acquire("bob", max_total=2, max_per_user=1) is None
    assert gate.acquire("charlie", max_total=2, max_per_user=1) == "global"

    gate.release("alice")
    assert gate.acquire("alice", max_total=2, max_per_user=1) is None
    gate.release("bob")
    gate.release("alice")


def test_anonymous_upload_is_rejected_before_multipart_parsing() -> None:
    client = TestClient(web_app.app)

    response = client.post(
        "/api/jobs",
        content=b"this is deliberately not a valid multipart body",
        headers={"Content-Type": "multipart/form-data; boundary=invalid"},
    )

    assert response.status_code == 401
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_streaming_upload_limit_rejects_body_without_content_length() -> None:
    sent = []
    messages = [
        {"type": "http.request", "body": b"1234", "more_body": True},
        {"type": "http.request", "body": b"5678", "more_body": False},
    ]

    async def receive():
        return messages.pop(0)

    async def endpoint(scope, receive, send):
        while True:
            message = await receive()
            if not message.get("more_body", False):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def send(message):
        sent.append(message)

    middleware = UploadBodyLimitMiddleware(endpoint, maximum_size=5)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "root_path": "",
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }

    asyncio.run(middleware(scope, receive, send))

    response_start = next(message for message in sent if message["type"] == "http.response.start")
    headers = {key.decode().lower(): value.decode() for key, value in response_start["headers"]}
    assert response_start["status"] == 413
    assert headers["cache-control"] == "no-store"
    assert headers["x-content-type-options"] == "nosniff"


def test_authentication_json_body_limit_rejects_oversized_registration_payload() -> None:
    sent = []
    messages = [
        {"type": "http.request", "body": b"x" * (16 * 1024 + 1), "more_body": False},
    ]

    async def receive():
        return messages.pop(0)

    async def endpoint(scope, receive, send):
        await receive()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def send(message):
        sent.append(message)

    middleware = UploadBodyLimitMiddleware(endpoint, maximum_size=2 * 1024**3)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/auth/register",
        "raw_path": b"/api/auth/register",
        "query_string": b"",
        "root_path": "",
        "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }

    asyncio.run(middleware(scope, receive, send))

    response_start = next(message for message in sent if message["type"] == "http.response.start")
    headers = {key.decode().lower(): value.decode() for key, value in response_start["headers"]}
    assert response_start["status"] == 413
    assert headers["cache-control"] == "no-store"


def test_storage_quota_reserves_space_for_the_result_archive(tmp_path, monkeypatch) -> None:
    user_root = tmp_path / "users" / "user-1"
    input_dir = user_root / "jobs" / "job-1" / "input"
    input_dir.mkdir(parents=True)
    (input_dir / "track.mp3").write_bytes(b"x" * 100)

    monkeypatch.setattr(
        web_app,
        "settings",
        replace(web_app.settings, max_user_storage_bytes=250, max_total_storage_bytes=500),
    )
    with pytest.raises(web_app.StorageQuotaExceededError, match="stockage de ce compte"):
        web_app._check_storage_capacity(user_root, tmp_path / "users", input_dir)


def test_cleanup_removes_old_temporary_uploads_but_keeps_recent_files(
    tmp_path, monkeypatch
) -> None:
    _configure_test_storage(tmp_path, monkeypatch)
    temporary_root = tmp_path / "temporary"
    temporary_root.mkdir()
    monkeypatch.setenv("TMPDIR", str(temporary_root))

    expired = temporary_root / "old-upload.tmp"
    recent = temporary_root / "recent-upload.tmp"
    expired.write_bytes(b"old temporary data")
    recent.write_bytes(b"recent temporary data")
    old_timestamp = time.time() - 11 * 24 * 60 * 60
    os.utime(expired, (old_timestamp, old_timestamp))

    web_app.cleanup_expired_data()

    assert not expired.exists()
    assert recent.is_file()


def _origin_request(origin: str, host: str = "localhost:8000") -> Request:
    return Request(
        {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/auth/login",
            "raw_path": b"/api/auth/login",
            "query_string": b"",
            "root_path": "",
            "headers": [
                (b"host", host.encode()),
                (b"origin", origin.encode()),
            ],
            "client": ("127.0.0.1", 12345),
            "server": ("localhost", 8000),
        }
    )


def test_secure_cookie_mode_allows_only_same_origin_localhost_over_http(monkeypatch) -> None:
    monkeypatch.setattr(web_app, "settings", replace(web_app.settings, cookie_secure=True))

    web_app._validate_same_origin(_origin_request("http://localhost:8000"))
    web_app._validate_same_origin(_origin_request("https://localhost:8000"))

    with pytest.raises(HTTPException, match="HTTPS"):
        web_app._validate_same_origin(
            _origin_request("http://nas.example:8000", host="nas.example:8000")
        )


def test_expired_legacy_single_user_workspaces_are_removed(tmp_path, monkeypatch) -> None:
    _configure_test_storage(tmp_path, monkeypatch)
    legacy_root = tmp_path / "jobs"
    old_workspace = legacy_root / "old-job" / "input"
    old_workspace.mkdir(parents=True)
    (old_workspace / "track.mp3").write_bytes(b"old")
    old_timestamp = time.time() - 11 * 24 * 60 * 60
    os.utime(legacy_root / "old-job", (old_timestamp, old_timestamp))

    web_app.cleanup_expired_data()

    assert not (legacy_root / "old-job").exists()


def test_docs_are_disabled_on_self_hosted_instance() -> None:
    client = TestClient(web_app.app)
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    assert client.get("/health").json() == {"status": "ok"}



def test_library_integration_requires_a_valid_bearer_token(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("INTEGRATION_API_TOKEN", "a" * 64)
    monkeypatch.setenv("INTEGRATION_LIBRARY_ROOT", str(tmp_path))
    (tmp_path / "track.mp3").write_bytes(b"audio")
    client = TestClient(web_app.app)

    missing = client.post("/api/v1/library/enrich", json={"path": "track.mp3"})
    invalid = client.post(
        "/api/v1/library/enrich",
        json={"path": "track.mp3"},
        headers={"Authorization": "Bearer wrong"},
    )

    assert missing.status_code == 401
    assert invalid.status_code == 401


def test_library_integration_rejects_path_traversal(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("INTEGRATION_API_TOKEN", "b" * 64)
    monkeypatch.setenv("INTEGRATION_LIBRARY_ROOT", str(tmp_path))
    client = TestClient(web_app.app)

    response = client.post(
        "/api/v1/library/enrich",
        json={"path": "../outside.mp3"},
        headers={"Authorization": f"Bearer {'b' * 64}"},
    )

    assert response.status_code == 422


def test_library_integration_skips_files_that_already_have_lyrics(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("INTEGRATION_API_TOKEN", "c" * 64)
    monkeypatch.setenv("INTEGRATION_LIBRARY_ROOT", str(tmp_path))
    track = tmp_path / "track.mp3"
    track.write_bytes(b"audio")
    monkeypatch.setattr(web_app, "is_audio_file", lambda _path: True)
    monkeypatch.setattr(web_app, "read_existing_lyrics", lambda _path: "Déjà des paroles")
    monkeypatch.setattr(web_app, "read_existing_synced_lyrics", lambda _path: "")

    def unexpected_processor(_settings):
        raise AssertionError("A file with existing lyrics must not be processed.")

    monkeypatch.setattr(web_app, "LyricsProcessor", unexpected_processor)
    client = TestClient(web_app.app)
    response = client.post(
        "/api/v1/library/enrich",
        json={"path": "track.mp3"},
        headers={"Authorization": f"Bearer {'c' * 64}"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "already_has_lyrics"
