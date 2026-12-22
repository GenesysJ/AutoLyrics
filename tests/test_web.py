import time
import zipfile
from dataclasses import replace
from io import BytesIO

from fastapi.testclient import TestClient

import lyric_batcher.web.app as web_app


def test_upload_returns_all_non_audio_files_in_archive(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(web_app, "settings", replace(web_app.settings, data_dir=tmp_path))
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
    monkeypatch.setattr(web_app, "settings", replace(web_app.settings, data_dir=tmp_path))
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
    assert "Lyric Batcher" in home.text
    assert health.json() == {"status": "ok"}
