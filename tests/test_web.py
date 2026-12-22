import time
import zipfile
from dataclasses import replace
from io import BytesIO

from fastapi.testclient import TestClient

import autolyrics.web.app as web_app
from autolyrics.job_store import JobStore


def _configure_test_storage(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(web_app, "settings", replace(web_app.settings, data_dir=tmp_path))
    monkeypatch.setattr(web_app, "job_store", JobStore(tmp_path / "jobs.sqlite3"))


def test_upload_returns_all_non_audio_files_in_archive(tmp_path, monkeypatch) -> None:
    _configure_test_storage(tmp_path, monkeypatch)
    client = TestClient(web_app.app)
    response = client.post(
        "/api/jobs",
        files=[("files", ("notes.txt", b"keep this file", "text/plain"))],
    )
    assert response.status_code == 202
    job_id = response.json()["job_id"]

    payload = None
    for _ in range(100):
        status_response = client.get(f"/api/jobs/{job_id}")
        assert status_response.status_code == 200
        payload = status_response.json()
        if payload["status"] in {"completed", "failed"}:
            break
        time.sleep(0.02)

    assert payload is not None
    assert payload["status"] == "completed"
    download = client.get(f"/api/jobs/{job_id}/download")
    assert download.status_code == 200
    with zipfile.ZipFile(BytesIO(download.content)) as archive:
        assert archive.read("notes.txt") == b"keep this file"


def test_upload_rejects_zip_slip(tmp_path, monkeypatch) -> None:
    _configure_test_storage(tmp_path, monkeypatch)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("../../outside.txt", b"bad")
    client = TestClient(web_app.app)
    response = client.post(
        "/api/jobs",
        files=[("files", ("malicious.zip", buffer.getvalue(), "application/zip"))],
    )
    assert response.status_code == 400
    assert not (tmp_path / "outside.txt").exists()


def test_home_page_and_health_endpoint() -> None:
    client = TestClient(web_app.app)
    home = client.get("/")
    health = client.get("/health")

    assert home.status_code == 200
    assert "AutoLyrics" in home.text
    assert health.json() == {"status": "ok"}


def test_basic_auth_protects_ui_and_api_but_not_health(tmp_path, monkeypatch) -> None:
    _configure_test_storage(tmp_path, monkeypatch)
    monkeypatch.setattr(
        web_app,
        "settings",
        replace(web_app.settings, auth_username="nas-user", auth_password="correct-horse-battery"),
    )
    client = TestClient(web_app.app)

    assert client.get("/").status_code == 401
    denied_upload = client.post(
        "/api/jobs",
        files=[("files", ("notes.txt", b"hi", "text/plain"))],
    )
    assert denied_upload.status_code == 401
    assert client.get("/health").status_code == 200

    authenticated = TestClient(web_app.app, auth=("nas-user", "correct-horse-battery"))
    assert authenticated.get("/").status_code == 200


def test_docs_are_disabled_on_self_hosted_instance() -> None:
    client = TestClient(web_app.app)
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
