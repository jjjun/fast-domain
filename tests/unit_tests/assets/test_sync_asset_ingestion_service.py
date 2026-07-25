from __future__ import annotations

from contextlib import contextmanager
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from PIL import Image

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.exceptions import DuplicateResourceError, ValidationError
from tests.fixtures.assets import make_test_asset_item


def _build_existing_asset(*, asset_id: int = 1):
    asset = make_test_asset_item(
        id=asset_id,
        title="Existing",
        type=AssetType.IMAGE,
        identity_type="content_hash",
        identity_key="abc",
        storage_path="assets/general/existing.png",
        size_bytes=12,
        note="",
    )
    asset.deleted_at = None
    return asset


def test_create_or_link_image_from_bytes_reuses_existing_active_asset(monkeypatch: pytest.MonkeyPatch):
    from fast_domain.assets.services.sync_asset_ingestion_service import (
        SyncAssetIngestionService,
    )

    existing = _build_existing_asset()
    session = Mock()
    service = SyncAssetIngestionService(session=session)
    service.asset_repo = Mock()
    service.asset_repo.get_by_identity.return_value = existing

    upload_mock = Mock()
    monkeypatch.setattr(
        "fast_domain.assets.services.sync_asset_ingestion_service.file_upload_service.upload_file",
        upload_mock,
    )

    result = service.create_or_link_image_from_bytes(
        content=b"same-image",
        filename="cover.png",
        source="unit",
    )

    assert result is existing
    upload_mock.assert_not_called()


def test_create_or_link_image_from_bytes_rejects_existing_deleted_asset():
    from fast_domain.assets.services.sync_asset_ingestion_service import (
        SyncAssetIngestionService,
    )

    deleted_asset = _build_existing_asset(asset_id=2)
    deleted_asset.deleted_at = "2026-03-26T00:00:00Z"

    service = SyncAssetIngestionService(session=Mock())
    service.asset_repo = Mock()
    service.asset_repo.get_by_identity.return_value = deleted_asset

    with pytest.raises(DuplicateResourceError):
        service.create_or_link_image_from_bytes(
            content=b"same-image",
            filename="cover.png",
            source="unit",
        )


def test_create_or_link_image_from_bytes_uploads_and_persists_new_asset(monkeypatch: pytest.MonkeyPatch):
    from fast_domain.assets.services.sync_asset_ingestion_service import (
        SyncAssetIngestionService,
    )

    session = Mock()
    service = SyncAssetIngestionService(session=session)
    service.asset_repo = Mock()
    service.asset_repo.get_by_identity.return_value = None

    monkeypatch.setattr(
        "fast_domain.assets.services.sync_asset_ingestion_service.file_upload_service.upload_file",
        AsyncMock(
            return_value={
                "file_path": "C:/tmp/uploads/assets/anime/test.png",
                "relative_path": "assets/anime/test.png",
                "file_size": 128,
                "mime_type": "image/png",
            }
        ),
    )

    result = service.create_or_link_image_from_bytes(
        content=(
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x03"
            b"\x08\x02\x00\x00\x00\x12\x16\xf1M\x00\x00\x00\x16IDATx\x9cc\xfc\xcf"
            b"\xc0\xc0\xc0\xc0\xc0\xc4\xc0\xc0\xc0\x00\x00\r\x1d\x01\x03j\xc2\x9b\xe9"
            b"\x00\x00\x00\x00IEND\xaeB`\x82"
        ),
        filename="test.png",
        group="anime",
        metadata={"source_domain": "ani_dani"},
        source="ani_dani",
        width=2,
        height=3,
    )

    assert result.type == AssetType.IMAGE
    assert result.storage_path == "assets/anime/test.png"
    assert result.meta == {"source_domain": "ani_dani"}
    assert result.image is not None
    assert result.image.width == 2
    assert result.image.height == 3
    session.commit.assert_called_once()


def test_create_or_link_image_from_bytes_deletes_uploaded_file_when_commit_fails(
    monkeypatch: pytest.MonkeyPatch,
):
    from fast_domain.assets.services.sync_asset_ingestion_service import (
        SyncAssetIngestionService,
    )

    session = Mock()
    session.commit.side_effect = RuntimeError("db failed")
    service = SyncAssetIngestionService(session=session)
    service.asset_repo = Mock()
    service.asset_repo.get_by_identity.return_value = None

    monkeypatch.setattr(
        "fast_domain.assets.services.sync_asset_ingestion_service.file_upload_service.upload_file",
        AsyncMock(
            return_value={
                "file_path": "C:/tmp/uploads/assets/general/test.png",
                "relative_path": "assets/general/test.png",
                "file_size": 128,
                "mime_type": "image/png",
            }
        ),
    )
    delete_mock = Mock(return_value=True)
    monkeypatch.setattr(
        "fast_domain.assets.services.sync_asset_ingestion_service.file_upload_service.delete_file",
        delete_mock,
    )

    with pytest.raises(Exception):
        service.create_or_link_image_from_bytes(
            content=(
                b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
                b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf"
                b"\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
            ),
            filename="test.png",
            source="unit",
        )

    session.rollback.assert_called_once()
    delete_mock.assert_called_once_with("C:/tmp/uploads/assets/general/test.png")


def test_download_image_bytes_rejects_non_image_content_type():
    from fast_domain.assets.services.sync_asset_ingestion_service import (
        SyncAssetIngestionService,
    )

    service = SyncAssetIngestionService(session=Mock())
    response = SimpleNamespace(
        headers={"Content-Type": "text/plain"},
        history=[],
        iter_content=lambda chunk_size: iter([b"hello"]),
        raise_for_status=lambda: None,
    )

    with pytest.raises(ValidationError):
        service._read_image_bytes_from_response(response, url="https://example.com/test.txt")


def test_download_image_bytes_rejects_payload_over_limit():
    from fast_domain.assets.services.sync_asset_ingestion_service import (
        SyncAssetIngestionService,
    )

    service = SyncAssetIngestionService(session=Mock(), max_download_size_bytes=4)
    response = SimpleNamespace(
        headers={"Content-Type": "image/png"},
        history=[],
        iter_content=lambda chunk_size: iter([b"123", b"45"]),
        raise_for_status=lambda: None,
    )

    with pytest.raises(ValidationError):
        service._read_image_bytes_from_response(response, url="https://example.com/test.png")


def test_download_image_bytes_normalizes_filename_to_detected_jpeg_format():
    from fast_domain.assets.services.sync_asset_ingestion_service import (
        SyncAssetIngestionService,
    )

    service = SyncAssetIngestionService(session=Mock())
    content = _image_bytes("JPEG")
    response = SimpleNamespace(
        headers={"Content-Type": "image/jpeg"},
        history=[],
        content=content,
        raise_for_status=lambda: None,
    )

    downloaded_content, filename, content_type = service._read_image_bytes_from_response(
        response,
        url="https://example.com/images/keyvisual.png",
    )

    assert downloaded_content == content
    assert filename == "keyvisual.jpg"
    assert content_type == "image/jpeg"


def test_download_image_bytes_uses_detected_format_when_image_content_type_disagrees():
    from fast_domain.assets.services.sync_asset_ingestion_service import (
        SyncAssetIngestionService,
    )

    service = SyncAssetIngestionService(session=Mock())
    content = _image_bytes("JPEG")
    response = SimpleNamespace(
        headers={"Content-Type": "image/png"},
        history=[],
        content=content,
        raise_for_status=lambda: None,
    )

    _, filename, content_type = service._read_image_bytes_from_response(
        response,
        url="https://example.com/images/banner.webp",
    )

    assert filename == "banner.jpg"
    assert content_type == "image/jpeg"


def test_download_image_bytes_rejects_redirect_to_private_network():
    from fast_domain.assets.services.sync_asset_ingestion_service import (
        SyncAssetIngestionService,
    )

    service = SyncAssetIngestionService(session=Mock())
    service.request_session = Mock()
    service.request_session.get.return_value = SimpleNamespace(
        status_code=302,
        headers={"location": "http://127.0.0.1/private.png"},
    )

    with pytest.raises(ValidationError, match="non-public"):
        service._get_with_redirect_guard("https://example.com/image.png")


def test_get_with_redirect_guard_uses_guarded_httpx_client(monkeypatch: pytest.MonkeyPatch):
    from fast_domain.assets.services.sync_asset_ingestion_service import (
        SyncAssetIngestionService,
    )

    service = SyncAssetIngestionService(session=Mock())
    response = SimpleNamespace(
        status_code=200,
        headers={"Content-Type": "image/png"},
        history=[],
        iter_bytes=lambda chunk_size: iter([_MINIMAL_PNG]),
        raise_for_status=lambda: None,
    )
    class FakeClient:
        def stream(self, method, url, follow_redirects):
            return fake_stream(method, url, follow_redirects)

    client = FakeClient()

    @contextmanager
    def fake_stream(method, url, follow_redirects):
        assert method == "GET"
        assert url == "https://example.com/image.png"
        assert follow_redirects is False
        yield response

    @contextmanager
    def fake_client(**kwargs):
        assert kwargs["follow_redirects"] is False
        assert kwargs["allow_private_networks"] is False
        yield client

    monkeypatch.setattr(
        "fast_domain.assets.services.sync_asset_ingestion_service.build_guarded_httpx_client",
        fake_client,
    )

    downloaded = service._get_with_redirect_guard("https://example.com/image.png")

    assert downloaded.status_code == 200
    assert downloaded.content == _MINIMAL_PNG


def test_create_or_link_image_from_url_delegates_downloaded_bytes(monkeypatch: pytest.MonkeyPatch):
    from fast_domain.assets.services.sync_asset_ingestion_service import (
        SyncAssetIngestionService,
    )

    service = SyncAssetIngestionService(session=Mock())
    download_mock = Mock(
        return_value=(
            b"img-bytes",
            "from-url.png",
            "image/png",
        )
    )
    create_mock = Mock(return_value="asset")
    monkeypatch.setattr(service, "_download_image_bytes", download_mock)
    monkeypatch.setattr(service, "create_or_link_image_from_bytes", create_mock)

    result = service.create_or_link_image_from_url(
        url="https://example.com/path/image.png",
        group="anime",
        metadata={"source_domain": "ani_dani"},
        source="ani_dani",
    )

    assert result == "asset"
    create_mock.assert_called_once_with(
        content=b"img-bytes",
        filename="from-url.png",
        group="anime",
        title=None,
        note="",
        metadata={"source_domain": "ani_dani", "source_url": "https://example.com/path/image.png"},
        width=0,
        height=0,
        content_type="image/png",
        source="ani_dani",
    )


_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x03"
    b"\x08\x02\x00\x00\x00\x12\x16\xf1M\x00\x00\x00\x16IDATx\x9cc\xfc\xcf"
    b"\xc0\xc0\xc0\xc0\xc0\xc4\xc0\xc0\xc0\x00\x00\r\x1d\x01\x03j\xc2\x9b\xe9"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _image_bytes(image_format: str) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (2, 3), color="red").save(buf, format=image_format)
    return buf.getvalue()


def test_create_or_link_image_from_bytes_persists_source(monkeypatch: pytest.MonkeyPatch):
    from fast_domain.assets.services.sync_asset_ingestion_service import (
        SyncAssetIngestionService,
    )

    session = Mock()
    service = SyncAssetIngestionService(session=session)
    service.asset_repo = Mock()
    service.asset_repo.get_by_identity.return_value = None

    monkeypatch.setattr(
        "fast_domain.assets.services.sync_asset_ingestion_service.file_upload_service.upload_file",
        AsyncMock(
            return_value={
                "file_path": "C:/tmp/uploads/assets/general/test.png",
                "relative_path": "assets/general/test.png",
                "file_size": 128,
                "mime_type": "image/png",
            }
        ),
    )

    result = service.create_or_link_image_from_bytes(
        content=_MINIMAL_PNG,
        filename="test.png",
        width=2,
        height=3,
        source="ani_dani",
    )

    assert result.source == "ani_dani"


def test_create_or_link_image_from_bytes_rejects_blank_source(monkeypatch: pytest.MonkeyPatch):
    from fast_domain.assets.services.sync_asset_ingestion_service import (
        SyncAssetIngestionService,
    )

    session = Mock()
    service = SyncAssetIngestionService(session=session)
    service.asset_repo = Mock()
    service.asset_repo.get_by_identity.return_value = None

    monkeypatch.setattr(
        "fast_domain.assets.services.sync_asset_ingestion_service.file_upload_service.upload_file",
        AsyncMock(
            return_value={
                "file_path": "C:/tmp/uploads/assets/general/test.png",
                "relative_path": "assets/general/test.png",
                "file_size": 128,
                "mime_type": "image/png",
            }
        ),
    )

    with pytest.raises(ValidationError, match="source is required"):
        service.create_or_link_image_from_bytes(
            content=_MINIMAL_PNG,
            filename="test.png",
            width=2,
            height=3,
            source="  ",
        )


def test_create_or_link_image_from_bytes_does_not_overwrite_source_on_existing_asset():
    from fast_domain.assets.services.sync_asset_ingestion_service import (
        SyncAssetIngestionService,
    )

    existing = make_test_asset_item(
        id=99,
        title="Existing",
        type=AssetType.IMAGE,
        identity_type="content_hash",
        identity_key="dup",
        storage_path="assets/general/dup.png",
        size_bytes=10,
        note="",
        source="original_domain",
    )
    existing.deleted_at = None

    service = SyncAssetIngestionService(session=Mock())
    service.asset_repo = Mock()
    service.asset_repo.get_by_identity.return_value = existing

    result = service.create_or_link_image_from_bytes(
        content=_MINIMAL_PNG,
        filename="dup.png",
        source="other_domain",
    )

    # 既存アセットがそのまま返り、source は上書きされない
    assert result is existing
    assert result.source == "original_domain"
