from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from fast_domain.testing import authenticated_request, create_test_user_with_role

PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"


@pytest.fixture
def files_auth_client(auth_client_factory, tmp_path, monkeypatch) -> tuple[TestClient, object]:
    from fast_domain import create_app
    from fast_domain.auth.api.routes import create_auth_router
    from fast_domain.config import config

    monkeypatch.setattr(config.auth, "enable", True)
    monkeypatch.setattr(config.auth, "enable_cookie", False)
    monkeypatch.setattr(config.auth, "allow_user_registration", True)
    uploads_root = tmp_path / "uploads"
    monkeypatch.setattr(config.files, "upload_path", str(uploads_root))
    monkeypatch.setattr(config.files, "upload_file_path", None)
    monkeypatch.setattr(config.files, "upload_asset_path", None)
    monkeypatch.setattr(config.files, "default_group", "anime")
    monkeypatch.setattr(config.files, "max_request_body_bytes", 1024)

    app = create_app(routers=[create_auth_router()])
    client = auth_client_factory(app)
    return client, uploads_root


def _multipart_body(*files: tuple[str, bytes], boundary: bytes) -> bytes:
    parts = []
    for filename, content in files:
        parts.extend(
            [
                b"--" + boundary,
                b'Content-Disposition: form-data; name="file"; filename="'
                + filename.encode("ascii")
                + b'"',
                b"Content-Type: image/png",
                b"",
                content,
            ]
        )
    parts.extend([b"--" + boundary + b"--", b""])
    return b"\r\n".join(parts)


def _run_asgi_request(
    app,
    *,
    path: str,
    body: bytes,
    headers: list[tuple[bytes, bytes]],
    chunk_size: int,
) -> tuple[int, bytes, int]:
    messages = []
    chunks = [body[index : index + chunk_size] for index in range(0, len(body), chunk_size)]
    receive_index = 0
    received_bytes = 0

    async def receive():
        nonlocal receive_index, received_bytes
        if receive_index == len(chunks):
            return {"type": "http.disconnect"}
        chunk = chunks[receive_index]
        receive_index += 1
        received_bytes += len(chunk)
        return {
            "type": "http.request",
            "body": chunk,
            "more_body": receive_index < len(chunks),
        }

    async def send(message):
        messages.append(message)

    async def invoke():
        await app(
            {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.3"},
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "path": path,
                "raw_path": path.encode("ascii"),
                "query_string": b"",
                "root_path": "",
                "headers": headers,
                "client": ("testclient", 123),
                "server": ("testserver", 80),
                "state": {},
            },
            receive,
            send,
        )

    asyncio.run(invoke())
    status = next(
        message["status"]
        for message in messages
        if message["type"] == "http.response.start"
    )
    response_body = b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.response.body"
    )
    return status, response_body, received_bytes


def test_file_upload_route_requires_admin_authentication(files_auth_client):
    client, _ = files_auth_client
    response = client.post(
        "/files/upload",
        files={"file": ("poster.png", PNG_BYTES, "image/png")},
        data={"group": "anime"},
    )
    assert response.status_code == 401


def test_file_upload_route_forbids_non_admin_user(files_auth_client):
    client, _ = files_auth_client
    user_auth = create_test_user_with_role(
        client,
        email="files-user@example.com",
        role="user",
    )

    response = authenticated_request(
        client,
        "POST",
        "/files/upload",
        user_auth["access_token"],
        files={"file": ("poster.png", PNG_BYTES, "image/png")},
        data={"group": "anime"},
    )
    assert response.status_code == 403


def test_file_upload_route_stores_under_files_group_for_admin(files_auth_client):
    client, uploads_root = files_auth_client
    admin_auth = create_test_user_with_role(
        client,
        email="files-admin@example.com",
        role="admin",
    )

    response = authenticated_request(
        client,
        "POST",
        "/files/upload",
        admin_auth["access_token"],
        files={"file": ("poster.png", PNG_BYTES, "image/png")},
        data={"group": "anime"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["relative_path"].startswith("files/anime/")
    stored_path = uploads_root / payload["relative_path"]
    assert stored_path.exists()


def test_file_upload_route_rejects_drive_relative_group_without_writing(
    files_auth_client,
):
    client, uploads_root = files_auth_client
    admin_auth = create_test_user_with_role(
        client,
        email="files-drive-relative-admin@example.com",
        role="admin",
    )
    group = f"C:issue512{uploads_root.parent.name[-40:]}"
    escaped_path = Path(group).resolve()
    assert not escaped_path.exists()

    response = authenticated_request(
        client,
        "POST",
        "/files/upload",
        admin_auth["access_token"],
        files={"file": ("poster.png", PNG_BYTES, "image/png")},
        data={"group": group},
    )

    assert response.status_code in {400, 422}
    assert not uploads_root.exists()
    assert not escaped_path.exists()


@pytest.mark.parametrize("content_length", [None, b"1"], ids=["chunked", "false-small"])
def test_oversized_anonymous_multipart_is_rejected_before_full_read(
    files_auth_client,
    content_length,
):
    client, _ = files_auth_client
    boundary = b"request-body-limit"
    body = _multipart_body(
        ("first.png", b"a" * 900),
        ("second.png", b"b" * 900),
        boundary=boundary,
    )
    headers = [
        (b"content-type", b"multipart/form-data; boundary=" + boundary),
    ]
    if content_length is None:
        headers.append((b"transfer-encoding", b"chunked"))
    else:
        headers.append((b"content-length", content_length))

    status, response_body, received_bytes = _run_asgi_request(
        client.app,
        path="/files/upload",
        body=body,
        headers=headers,
        chunk_size=128,
    )

    assert received_bytes <= 1024 + 128
    assert received_bytes < len(body)
    assert status == 413
    assert response_body == b"Request body too large"


def test_declared_oversized_content_length_is_rejected_without_reading(files_auth_client):
    client, _ = files_auth_client
    body = _multipart_body(("large.png", b"a" * 1200), boundary=b"declared-limit")

    status, response_body, received_bytes = _run_asgi_request(
        client.app,
        path="/files/upload",
        body=body,
        headers=[
            (b"content-type", b"multipart/form-data; boundary=declared-limit"),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
        chunk_size=128,
    )

    assert status == 413
    assert received_bytes == 0
    assert response_body == b"Request body too large"


def test_oversized_json_body_is_rejected_before_json_parsing(monkeypatch):
    from fastapi import APIRouter

    from fast_domain import create_app
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "max_request_body_bytes", 64)
    router = APIRouter()

    @router.post("/json")
    async def read_json(request: Request):
        return await request.json()

    app = create_app(routers=[router])
    body = b'{"value":"' + b"x" * 256 + b'"}'

    status, response_body, received_bytes = _run_asgi_request(
        app,
        path="/json",
        body=body,
        headers=[
            (b"content-type", b"application/json"),
            (b"transfer-encoding", b"chunked"),
        ],
        chunk_size=16,
    )

    assert received_bytes <= 64 + 16
    assert received_bytes < len(body)
    assert status == 413
    assert response_body == b"Request body too large"


def test_file_upload_route_uses_default_group_when_omitted(files_auth_client):
    client, uploads_root = files_auth_client
    admin_auth = create_test_user_with_role(
        client,
        email="files-default-group-admin@example.com",
        role="admin",
    )

    response = authenticated_request(
        client,
        "POST",
        "/files/upload",
        admin_auth["access_token"],
        files={"file": ("poster.png", PNG_BYTES, "image/png")},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["relative_path"].startswith("files/anime/")
    stored_path = uploads_root / payload["relative_path"]
    assert stored_path.exists()
