import time
import zipfile
from dataclasses import replace
from io import BytesIO

from fastapi.testclient import TestClient

import autolyrics.web.app as web_app
from autolyrics.auth import AuthStore
from autolyrics.job_store import JobStore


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


def test_registration_hashes_password_and_sets_secure_session_cookies(tmp_path, monkeypatch) -> None:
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
    user = _register(client, "alice")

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


def test_docs_are_disabled_on_self_hosted_instance() -> None:
    client = TestClient(web_app.app)
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    assert client.get("/health").json() == {"status": "ok"}
