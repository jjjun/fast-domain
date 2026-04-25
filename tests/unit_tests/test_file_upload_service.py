from pathlib import Path

import pytest

from fast_domain.exceptions import FileSizeExceededError
from fast_domain.files.service import FileUploadService


class ChunkedUpload:
    filename = "large.png"

    def __init__(self, chunks: list[bytes]):
        self._chunks = list(chunks)

    async def read(self, size: int = -1) -> bytes:
        del size
        if not self._chunks:
            return b""
        return self._chunks.pop(0)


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
