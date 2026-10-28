from __future__ import annotations

import pytest

from fast_domain.assets.services.storage_helpers import save_or_overwrite_asset_file
from fast_domain.config import config
from fast_domain.files import file_upload_service


def test_save_or_overwrite_asset_file_writes_new_file(monkeypatch, tmp_path):
    upload_root = tmp_path / "uploads"
    monkeypatch.setattr(config.files, "upload_path", str(upload_root))

    storage_path, size = save_or_overwrite_asset_file(
        existing_path=None,
        upload_root=upload_root,
        group="youtube",
        filename="thumb.jpg",
        content=b"image",
    )

    assert size == 5
    assert storage_path.startswith("assets/youtube/assets_youtube_")
    assert (upload_root / storage_path).read_bytes() == b"image"


def test_save_or_overwrite_asset_file_overwrites_existing_file(monkeypatch, tmp_path):
    upload_root = tmp_path / "uploads"
    monkeypatch.setattr(config.files, "upload_path", str(upload_root))
    existing_file = upload_root / "assets" / "youtube" / "thumb.jpg"
    existing_file.parent.mkdir(parents=True)
    existing_file.write_bytes(b"old")

    storage_path, size = save_or_overwrite_asset_file(
        existing_path="assets/youtube/thumb.jpg",
        upload_root=upload_root,
        group="youtube",
        filename="ignored.jpg",
        content=b"new-image",
    )

    assert storage_path == "assets/youtube/thumb.jpg"
    assert size == 9
    assert existing_file.read_bytes() == b"new-image"


def test_save_or_overwrite_asset_file_moves_source_file(monkeypatch, tmp_path):
    upload_root = tmp_path / "uploads"
    monkeypatch.setattr(config.files, "upload_path", str(upload_root))
    source = tmp_path / "source.mp4"
    source.write_bytes(b"video")

    storage_path, size = save_or_overwrite_asset_file(
        existing_path=None,
        upload_root=upload_root,
        group="youtube",
        filename="download.mp4",
        source_path=source,
    )

    assert size == 5
    assert source.exists() is False
    assert (upload_root / storage_path).read_bytes() == b"video"


def test_save_or_overwrite_asset_file_rejects_existing_path_outside_upload_root(
    monkeypatch,
    tmp_path,
):
    upload_root = tmp_path / "uploads"
    monkeypatch.setattr(config.files, "upload_path", str(upload_root))

    with pytest.raises(ValueError, match="outside upload root"):
        save_or_overwrite_asset_file(
            existing_path="../outside.jpg",
            upload_root=upload_root,
            group="youtube",
            filename="ignored.jpg",
            content=b"image",
        )


def test_save_or_overwrite_asset_file_requires_one_input(tmp_path):
    with pytest.raises(ValueError, match="exactly one"):
        save_or_overwrite_asset_file(
            existing_path=None,
            upload_root=tmp_path,
            group="youtube",
            filename="empty.jpg",
        )


@pytest.mark.parametrize("use_source_path", [False, True])
def test_save_or_overwrite_asset_file_stores_root_relative_path_behind_symlinked_data_path(
    symlinked_data_path,
    tmp_path,
    use_source_path,
):
    source = tmp_path / "source.jpg"
    inputs = {"content": b"image"}
    if use_source_path:
        source.write_bytes(b"image")
        inputs = {"source_path": source}

    storage_path, size = save_or_overwrite_asset_file(
        existing_path=None,
        upload_root=file_upload_service.get_base_upload_dir(),
        group="youtube",
        filename="thumb.jpg",
        **inputs,
    )

    assert size == 5
    assert storage_path.startswith("assets/youtube/assets_youtube_")
    stored = config.files.resolve_storage_path(config.data_path, storage_path)
    assert stored.read_bytes() == b"image"


@pytest.mark.parametrize("use_source_path", [False, True])
def test_save_or_overwrite_asset_file_rejects_group_outside_upload_root_without_writing(
    tmp_path,
    monkeypatch,
    use_source_path,
):
    upload_root = tmp_path / "uploads"
    elsewhere = tmp_path / "elsewhere"
    monkeypatch.setattr(config.files, "upload_path", str(upload_root))
    monkeypatch.setattr(config.files, "upload_asset_path", str(elsewhere))
    source = tmp_path / "source.jpg"
    inputs = {"content": b"image"}
    if use_source_path:
        source.write_bytes(b"image")
        inputs = {"source_path": source}

    with pytest.raises(ValueError, match="outside upload root"):
        save_or_overwrite_asset_file(
            existing_path=None,
            upload_root=upload_root,
            group="youtube",
            filename="thumb.jpg",
            **inputs,
        )

    assert not elsewhere.exists()
    assert source.exists() is use_source_path
