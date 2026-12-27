from __future__ import annotations

from pathlib import Path

import pytest

from fast_domain.assets.services.storage_helpers import save_or_overwrite_asset_file
from fast_domain.config import config
from fast_domain.files import file_upload_service
from tests.fixtures.upload_tree import (
    STORED_PATHS_OF_THE_INSIDE_FILE,
    STORED_PATHS_OUTSIDE_THE_ROOT,
    STORED_PATHS_WITH_NUL,
    WINDOWS_ONLY,
    build_upload_tree,
    fail_resolving,
    link_directory,
    link_file,
)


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


def _overwrite(upload_root, existing_path, content=b"new-content"):
    return save_or_overwrite_asset_file(
        existing_path=existing_path,
        upload_root=upload_root,
        group="youtube",
        filename="ignored.mp4",
        content=content,
    )


@pytest.mark.parametrize("stored_path", STORED_PATHS_OF_THE_INSIDE_FILE)
def test_save_or_overwrite_asset_file_overwrites_the_file_inside_the_upload_root(
    tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)
    before = tree.files()
    existing_path = stored_path(tree)

    assert _overwrite(tree.root, existing_path) == (existing_path, 11)

    after = tree.files()
    assert after.pop("uploads/assets/youtube/inside.mp4") == b"new-content"
    before.pop("uploads/assets/youtube/inside.mp4")
    assert after == before


@pytest.mark.parametrize("stored_path", STORED_PATHS_OUTSIDE_THE_ROOT)
def test_save_or_overwrite_asset_file_writes_nothing_for_a_path_outside_the_upload_root(
    tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)
    before = tree.files()

    with pytest.raises(
        ValueError, match="^Asset storage path is outside upload root$"
    ):
        _overwrite(tree.root, stored_path(tree))

    assert tree.files() == before


@pytest.mark.parametrize("stored_path", STORED_PATHS_WITH_NUL)
def test_save_or_overwrite_asset_file_rejects_a_nul_character_as_outside_the_root(
    tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)
    before = tree.files()

    with pytest.raises(
        ValueError, match="^Asset storage path is outside upload root$"
    ):
        _overwrite(tree.root, stored_path)

    assert tree.files() == before


def test_save_or_overwrite_asset_file_rejects_a_path_that_cannot_be_resolved(
    tmp_path, monkeypatch
):
    tree = build_upload_tree(tmp_path)
    before = tree.files()
    fail_resolving(monkeypatch, tree.inside)

    with pytest.raises(
        ValueError, match="^Asset storage path is outside upload root$"
    ):
        _overwrite(tree.root, "assets/youtube/inside.mp4")

    assert tree.files() == before


def test_save_or_overwrite_asset_file_moves_the_source_only_into_the_upload_root(
    tmp_path,
):
    tree = build_upload_tree(tmp_path)
    source = tmp_path / "source.mp4"
    source.write_bytes(b"moved")

    with pytest.raises(ValueError, match="outside upload root"):
        save_or_overwrite_asset_file(
            existing_path="../outside.mp4",
            upload_root=tree.root,
            group="youtube",
            filename="ignored.mp4",
            source_path=source,
        )

    assert source.read_bytes() == b"moved"
    assert tree.outside.read_bytes() == b"outside"


def test_save_or_overwrite_asset_file_creates_a_missing_file_inside_the_upload_root(
    tmp_path,
):
    tree = build_upload_tree(tmp_path)

    assert _overwrite(tree.root, "assets/new/created.mp4") == (
        "assets/new/created.mp4",
        11,
    )

    assert (tree.root / "assets" / "new" / "created.mp4").read_bytes() == b"new-content"


def test_save_or_overwrite_asset_file_rejects_a_directory_link_that_leaves_the_upload_root(
    tmp_path,
):
    tree = build_upload_tree(tmp_path)
    link_directory(tree.outside_directory, tree.root / "assets" / "linked")
    before = tree.files()

    for existing_path in (
        "assets/linked/secret.mp4",
        "assets/linked/created.mp4",
        "assets/linked",
    ):
        with pytest.raises(ValueError, match="outside upload root"):
            _overwrite(tree.root, existing_path)

    assert tree.files() == before


def test_save_or_overwrite_asset_file_rejects_a_file_symlink_that_leaves_the_upload_root(
    tmp_path,
):
    tree = build_upload_tree(tmp_path)
    link_file(tree.outside, tree.root / "assets" / "youtube" / "linked.mp4")
    before = tree.files()

    with pytest.raises(ValueError, match="outside upload root"):
        _overwrite(tree.root, "assets/youtube/linked.mp4")

    assert tree.files() == before


def test_save_or_overwrite_asset_file_follows_a_directory_link_that_stays_inside(
    tmp_path,
):
    tree = build_upload_tree(tmp_path)
    link_directory(tree.inside.parent, tree.root / "assets" / "alias")

    assert _overwrite(tree.root, "assets/alias/inside.mp4") == (
        "assets/alias/inside.mp4",
        11,
    )

    assert tree.inside.read_bytes() == b"new-content"


@pytest.mark.parametrize("stored_path", STORED_PATHS_OF_THE_INSIDE_FILE)
def test_save_or_overwrite_asset_file_accepts_the_same_paths_under_a_linked_upload_root(
    tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)
    linked_root = tmp_path / "linked_uploads"
    link_directory(tree.root, linked_root)
    existing_path = stored_path(tree)

    assert _overwrite(linked_root, existing_path) == (existing_path, 11)

    assert tree.inside.read_bytes() == b"new-content"


@pytest.mark.parametrize("stored_path", STORED_PATHS_OUTSIDE_THE_ROOT)
def test_save_or_overwrite_asset_file_rejects_the_same_paths_under_a_linked_upload_root(
    tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)
    linked_root = tmp_path / "linked_uploads"
    link_directory(tree.root, linked_root)
    before = tree.files()

    with pytest.raises(ValueError, match="outside upload root"):
        _overwrite(linked_root, stored_path(tree))

    assert tree.files() == before


def test_save_or_overwrite_asset_file_accepts_a_relative_upload_root(
    tmp_path, monkeypatch
):
    tree = build_upload_tree(tmp_path)
    monkeypatch.chdir(tmp_path)
    before = tree.files()

    with pytest.raises(ValueError, match="outside upload root"):
        _overwrite(Path("uploads"), "../outside.mp4")
    assert tree.files() == before

    _overwrite(Path("uploads"), "assets/youtube/inside.mp4")
    assert tree.inside.read_bytes() == b"new-content"


@WINDOWS_ONLY
def test_save_or_overwrite_asset_file_joins_the_stored_path_onto_the_root_as_given(
    tmp_path, monkeypatch
):
    # The stored path is joined onto the upload root as the caller passed it, and
    # Windows removes ".." before it follows a link. A path that climbs out of a
    # linked root is therefore judged from the directory that holds the link.
    # This records how the join works today, so that a change of it is noticed.
    # Which base the stored path is joined onto is not a requirement.
    tree = build_upload_tree(tmp_path)
    (tmp_path / "links").mkdir()
    linked_root = tmp_path / "links" / "linked_uploads"
    link_directory(tree.root, linked_root)
    before = tree.files()

    with pytest.raises(ValueError, match="outside upload root"):
        _overwrite(linked_root, "../uploads/assets/youtube/inside.mp4")
    assert tree.files() == before

    _overwrite(linked_root, "../linked_uploads/assets/youtube/inside.mp4")
    assert tree.inside.read_bytes() == b"new-content"

    # A drive-relative path replaces a relative root that has no drive letter.
    monkeypatch.chdir(tmp_path)
    before = tree.files()
    with pytest.raises(ValueError, match="outside upload root"):
        _overwrite(Path("uploads"), f"{tree.root.drive}assets\\youtube\\inside.mp4")
    assert tree.files() == before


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
