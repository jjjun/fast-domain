from io import BytesIO

import pytest
from PIL import Image, features
from starlette.datastructures import UploadFile

from fast_domain.exceptions import (
    FileSizeExceededError,
    InvalidFileExtensionError,
    InvalidMimeTypeError,
)
from fast_domain.files.config import FileConfig
from fast_domain.files.service import FileUploadService


class ChunkedUpload:
    filename = "large.txt"

    def __init__(self, chunks: list[bytes]):
        self._chunks = list(chunks)

    async def read(self, size: int = -1) -> bytes:
        del size
        if not self._chunks:
            return b""
        return self._chunks.pop(0)


def _avif_bytes() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (4, 4)).save(buffer, format="AVIF")
    return buffer.getvalue()


@pytest.mark.skipif(not features.check("avif"), reason="Pillow lacks libavif support")
def test_detect_mime_from_header_detects_avif():
    assert FileUploadService().detect_mime_from_header(_avif_bytes()) == "image/avif"


def test_detect_mime_from_header_detects_mp4():
    data = b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00isommp42"

    assert FileUploadService().detect_mime_from_header(data) == "video/mp4"


def test_detect_mime_from_header_detects_quicktime():
    data = b"\x00\x00\x00\x10ftypqt  \x00\x00\x00\x00"

    assert FileUploadService().detect_mime_from_header(data) == "video/quicktime"


def test_detect_mime_from_header_does_not_detect_heic_as_avif():
    data = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"

    assert FileUploadService().detect_mime_from_header(data) != "image/avif"


@pytest.mark.skipif(not features.check("avif"), reason="Pillow lacks libavif support")
def test_bytes_upload_accepts_avif(tmp_path, monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))

    import asyncio

    result = asyncio.run(
        FileUploadService().upload_file(
            _avif_bytes(),
            filename="image.avif",
            content_type="image/avif",
        )
    )

    assert result["mime_type"] == "image/avif"
    assert result["file_extension"] == ".avif"


def test_save_file_streams_and_deletes_partial_file_when_size_exceeded(tmp_path, monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "max_file_size", 4)
    service = FileUploadService()
    target = tmp_path / "uploads" / "large.png"

    with pytest.raises(FileSizeExceededError):
        awaitable = service.save_file(ChunkedUpload([b"12", b"345"]), target)
        import asyncio

        asyncio.run(awaitable)

    assert not target.exists()


def test_save_file_streams_valid_upload(tmp_path, monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "max_file_size", 10)
    service = FileUploadService()
    target = tmp_path / "uploads" / "ok.png"

    import asyncio

    result = asyncio.run(service.save_file(ChunkedUpload([b"12", b"34"]), target))

    assert target.read_bytes() == b"1234"
    assert result["file_size"] == 4
    assert result["file_path"] == str(target)


def test_resolve_storage_path_rejects_paths_outside_upload_root(tmp_path):
    settings = FileConfig(upload_path=str(tmp_path / "uploads"))

    with pytest.raises(ValueError, match="outside upload root"):
        settings.resolve_storage_path(str(tmp_path), "../outside.txt")

    with pytest.raises(ValueError, match="outside upload root"):
        settings.resolve_storage_path(str(tmp_path), str(tmp_path / "outside.txt"))


def test_resolve_storage_path_allows_relative_path_inside_upload_root(tmp_path):
    settings = FileConfig(upload_path=str(tmp_path / "uploads"))

    resolved = settings.resolve_storage_path(str(tmp_path), "files/general/ok.txt")

    assert resolved == (tmp_path / "uploads" / "files" / "general" / "ok.txt").resolve(
        strict=False
    )


def test_delete_file_raises_for_invalid_storage_path(tmp_path, monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))
    service = FileUploadService()

    with pytest.raises(ValueError, match="outside upload root"):
        service.delete_file("../outside.txt")


def test_bytes_upload_validates_extension(tmp_path, monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))
    service = FileUploadService()

    with pytest.raises(InvalidFileExtensionError):
        import asyncio

        asyncio.run(service.upload_file(b"data", filename="malware.exe"))


def test_bytes_upload_validates_content_type(tmp_path, monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))
    service = FileUploadService()

    with pytest.raises(InvalidMimeTypeError):
        import asyncio

        asyncio.run(
            service.upload_file(
                b"data",
                filename="note.txt",
                content_type="application/x-msdownload",
            )
        )


def test_bytes_upload_rejects_image_extension_with_non_image_content(tmp_path, monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))
    service = FileUploadService()

    with pytest.raises(InvalidMimeTypeError):
        import asyncio

        asyncio.run(
            service.upload_file(
                b"<?php echo 'not an image'; ?>",
                filename="avatar.png",
                content_type="image/png",
            )
        )


def test_upload_file_rejects_mismatched_binary_content(tmp_path, monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))
    service = FileUploadService()
    upload = UploadFile(
        file=BytesIO(b"%PDF-not-a-png"),
        filename="image.png",
        headers={"content-type": "image/png"},
    )

    with pytest.raises(InvalidMimeTypeError):
        import asyncio

        asyncio.run(service.upload_file(upload))
