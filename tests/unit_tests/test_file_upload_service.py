import asyncio
import hashlib
import time
from io import BytesIO
from math import ceil
from pathlib import Path
from time import perf_counter

import psutil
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
from tests.fixtures.images import png_bytes


class ChunkedUpload:
    filename = "large.txt"

    def __init__(self, chunks: list[bytes]):
        self._chunks = list(chunks)

    async def read(self, size: int = -1) -> bytes:
        del size
        if not self._chunks:
            return b""
        return self._chunks.pop(0)


class CountingUpload(ChunkedUpload):
    def __init__(self, chunks: list[bytes]):
        super().__init__(chunks)
        self.read_count = 0

    async def read(self, size: int = -1) -> bytes:
        self.read_count += 1
        return await super().read(size)


class GeneratedUpload:
    filename = "large.txt"
    content_type = "text/plain"

    def __init__(self, size: int):
        self.remaining = size
        self.read_count = 0

    async def read(self, size: int = -1) -> bytes:
        self.read_count += 1
        if not self.remaining:
            return b""
        chunk_size = min(self.remaining, size if size >= 0 else self.remaining)
        self.remaining -= chunk_size
        return b"x" * chunk_size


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
    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))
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
    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))
    service = FileUploadService()
    target = tmp_path / "uploads" / "ok.png"

    import asyncio

    result = asyncio.run(service.save_file(ChunkedUpload([b"12", b"34"]), target))

    assert target.read_bytes() == b"1234"
    assert result["file_size"] == 4
    assert result["file_path"] == str(target)


def test_stage_upload_reads_once_hashes_and_commits(tmp_path, monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))
    upload = CountingUpload([b"first ", b"second"])
    service = FileUploadService()

    import asyncio

    staged = asyncio.run(service.stage_upload(upload, upload_kind="file"))
    result = asyncio.run(
        service.commit_staged_upload(staged, upload_kind="file", filename="note.txt")
    )

    assert upload.read_count == 3
    assert staged.content_hash == hashlib.sha256(b"first second").hexdigest()
    assert not staged.path.exists()
    assert Path(result["file_path"]).read_bytes() == b"first second"


def test_stage_upload_removes_temporary_file_when_size_limit_is_exceeded(
    tmp_path, monkeypatch
):
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))
    service = FileUploadService()

    with pytest.raises(FileSizeExceededError):
        import asyncio

        asyncio.run(
            service.stage_upload(
                ChunkedUpload([b"12", b"345"]),
                upload_kind="file",
                max_size=4,
            )
        )

    assert not list((tmp_path / "uploads").rglob(".*.upload"))


def test_stage_upload_keeps_event_loop_responsive_during_slow_disk_writes(
    tmp_path, monkeypatch
):
    from fast_domain.config import config
    from fast_domain.files.service import _write_chunk

    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))

    def slow_write(path, chunk):
        time.sleep(0.02)
        _write_chunk(path, chunk)

    monkeypatch.setattr("fast_domain.files.service._write_chunk", slow_write)

    async def stage_with_heartbeat():
        ticks = 0
        finished = False

        async def heartbeat():
            nonlocal ticks
            while not finished:
                ticks += 1
                await asyncio.sleep(0.001)

        heartbeat_task = asyncio.create_task(heartbeat())
        try:
            staged = await FileUploadService().stage_upload(
                ChunkedUpload([b"chunk"] * 10), upload_kind="file"
            )
        finally:
            finished = True
            await heartbeat_task
        await FileUploadService().discard_staged_upload(staged)
        return ticks

    assert asyncio.run(stage_with_heartbeat()) >= 3


@pytest.mark.parametrize(
    ("megabytes", "concurrency"),
    [
        (1, 1),
        pytest.param(1, 8, marks=pytest.mark.run_benchmark),
        pytest.param(10, 1, marks=pytest.mark.run_benchmark),
        pytest.param(10, 8, marks=pytest.mark.run_benchmark),
        pytest.param(50, 1, marks=pytest.mark.run_benchmark),
        pytest.param(50, 8, marks=pytest.mark.run_benchmark),
    ],
)
def test_stage_upload_benchmark_reports_streaming_metrics(
    tmp_path, monkeypatch, record_property, megabytes, concurrency
):
    from fast_domain.config import config

    payload_size = megabytes * 1024 * 1024
    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))
    uploads = [GeneratedUpload(payload_size) for _ in range(concurrency)]
    service = FileUploadService()
    process = psutil.Process()

    async def stage_uploads():
        staged_uploads = await asyncio.gather(
            *(service.stage_upload(upload, upload_kind="file") for upload in uploads)
        )
        await asyncio.gather(
            *(service.discard_staged_upload(staged) for staged in staged_uploads)
        )

    rss_before = process.memory_info().rss
    started_at = perf_counter()
    asyncio.run(stage_uploads())
    elapsed = perf_counter() - started_at
    rss_after = process.memory_info().rss

    expected_read_count = ceil(payload_size / (1024 * 1024)) + 1
    assert all(upload.read_count == expected_read_count for upload in uploads)
    benchmark_name = f"stage_upload_{megabytes}mb_concurrency_{concurrency}"
    record_property(f"{benchmark_name}_latency_seconds", elapsed)
    record_property(f"{benchmark_name}_rss_bytes", max(rss_before, rss_after))
    record_property(
        f"{benchmark_name}_stream_read_count",
        sum(upload.read_count for upload in uploads),
    )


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


def _png_upload(filename: str = "cover.png") -> UploadFile:
    return UploadFile(
        file=BytesIO(png_bytes()),
        filename=filename,
        headers={"content-type": "image/png"},
    )


def _assert_stored_path_is_served(relative_path: str, *, prefix: str, expected: bytes):
    from fast_domain.config import config

    assert relative_path.startswith(prefix)
    stored = config.files.resolve_storage_path(config.data_path, relative_path)
    assert stored.read_bytes() == expected


def _files_under(root: Path) -> list[Path]:
    return [path for path in root.rglob("*") if path.is_file()]


def test_bytes_upload_stores_root_relative_path_behind_symlinked_data_path(
    symlinked_data_path,
):
    content = png_bytes()

    result = asyncio.run(
        FileUploadService().upload_file(
            content,
            upload_kind="asset",
            group="anime",
            filename="cover.png",
        )
    )

    _assert_stored_path_is_served(
        result["relative_path"], prefix="assets/anime/assets_anime_", expected=content
    )


def test_bytes_upload_of_general_file_behind_symlinked_data_path(symlinked_data_path):
    result = asyncio.run(
        FileUploadService().upload_file(b"note", filename="note.txt")
    )

    _assert_stored_path_is_served(
        result["relative_path"], prefix="files/general/files_general_", expected=b"note"
    )


def test_upload_file_stores_root_relative_path_behind_symlinked_data_path(
    symlinked_data_path,
):
    result = asyncio.run(
        FileUploadService().upload_file(
            _png_upload(), upload_kind="asset", group="anime"
        )
    )

    _assert_stored_path_is_served(
        result["relative_path"], prefix="assets/anime/", expected=png_bytes()
    )


def test_staged_upload_commit_stores_root_relative_path_behind_symlinked_data_path(
    symlinked_data_path,
):
    service = FileUploadService()

    staged = asyncio.run(
        service.stage_upload(_png_upload(), upload_kind="asset", group="anime")
    )
    result = asyncio.run(
        service.commit_staged_upload(staged, upload_kind="asset", group="anime")
    )

    assert not staged.path.exists()
    _assert_stored_path_is_served(
        result["relative_path"], prefix="assets/anime/", expected=png_bytes()
    )


def test_save_file_stores_root_relative_path_behind_symlinked_data_path(
    symlinked_data_path,
):
    service = FileUploadService()
    target = service.get_upload_path(
        upload_kind="asset", group="anime", filename="cover.png"
    )

    result = asyncio.run(service.save_file(_png_upload(), target))

    assert result["relative_path"] == "assets/anime/cover.png"
    _assert_stored_path_is_served(
        result["relative_path"], prefix="assets/anime/", expected=png_bytes()
    )


def test_get_relative_path_rejects_path_outside_upload_root(tmp_path, monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))

    with pytest.raises(ValueError, match="outside upload root"):
        FileUploadService().get_relative_path(tmp_path / "elsewhere" / "cover.png")


@pytest.fixture
def asset_kind_outside_upload_root(tmp_path, monkeypatch):
    from fast_domain.config import config

    elsewhere = tmp_path / "elsewhere"
    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))
    monkeypatch.setattr(config.files, "upload_asset_path", str(elsewhere))
    return elsewhere


def test_bytes_upload_rejects_kind_override_outside_upload_root_without_writing(
    asset_kind_outside_upload_root,
):
    with pytest.raises(ValueError, match="outside upload root"):
        asyncio.run(
            FileUploadService().upload_file(
                png_bytes(),
                upload_kind="asset",
                group="anime",
                filename="cover.png",
            )
        )

    assert _files_under(asset_kind_outside_upload_root) == []


def test_upload_file_rejects_kind_override_outside_upload_root_without_writing(
    asset_kind_outside_upload_root,
):
    with pytest.raises(ValueError, match="outside upload root"):
        asyncio.run(
            FileUploadService().upload_file(
                _png_upload(), upload_kind="asset", group="anime"
            )
        )

    assert _files_under(asset_kind_outside_upload_root) == []


def test_save_file_rejects_path_outside_upload_root_without_writing(
    tmp_path, monkeypatch
):
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))
    target = tmp_path / "elsewhere" / "cover.png"

    with pytest.raises(ValueError, match="outside upload root"):
        asyncio.run(FileUploadService().save_file(_png_upload(), target))

    assert not target.exists()
