from __future__ import annotations

from fastapi.testclient import TestClient


def test_file_upload_route_stores_under_files_group(monkeypatch, tmp_path):
    from fast_domain import create_app
    from fast_domain.config import config
    from fast_domain.files.routers import router as files_router

    uploads_root = tmp_path / "uploads"
    monkeypatch.setattr(config.files, "upload_path", str(uploads_root))
    monkeypatch.setattr(config.files, "upload_general_path", None)
    monkeypatch.setattr(config.files, "upload_file_path", None)
    monkeypatch.setattr(config.files, "upload_asset_path", None)

    client = TestClient(create_app(routers=[files_router]))

    response = client.post(
        "/files/upload",
        files={"file": ("poster.png", b"poster-bytes", "image/png")},
        data={"group": "anime"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["relative_path"].startswith("files/anime/")
    stored_path = uploads_root / payload["relative_path"]
    assert stored_path.exists()

    fetch_response = client.get(f"/files/{payload['relative_path']}")
    assert fetch_response.status_code == 200
    assert fetch_response.content == b"poster-bytes"
