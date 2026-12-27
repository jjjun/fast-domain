from pathlib import Path

import pytest

from fast_domain.assets.services.youtube_download_cleanup import (
    YoutubeDownloadVariant,
    delete_youtube_download_files,
    storage_path_for,
)
from fast_domain.config import config
from fast_domain.files.config import FileConfig
from tests.fixtures.assets import make_youtube
from tests.fixtures.upload_tree import (
    STORED_PATHS_OF_THE_INSIDE_FILE,
    STORED_PATHS_OUTSIDE_THE_ROOT,
    STORED_PATHS_WITH_NUL,
    WINDOWS_ONLY,
    build_upload_tree,
    link_directory,
    link_file,
)


@pytest.mark.parametrize(
    ("variant", "storage_field", "storage_path"),
    [
        pytest.param(
            YoutubeDownloadVariant.DOWNLOAD,
            "download_storage_path",
            "assets/youtube/combined.mp4",
            id="download",
        ),
        pytest.param(
            YoutubeDownloadVariant.AUDIO,
            "download_audio_storage_path",
            "assets/youtube/audio.m4a",
            id="audio",
        ),
        pytest.param(
            YoutubeDownloadVariant.VIDEO,
            "download_video_storage_path",
            "assets/youtube/video.mp4",
            id="video",
        ),
        pytest.param(YoutubeDownloadVariant.DOWNLOAD, None, None, id="unset-download"),
    ],
)
def test_storage_path_for_download_variant(variant, storage_field, storage_path):
    youtube = (
        make_youtube(**{storage_field: storage_path})
        if storage_field is not None
        else make_youtube()
    )

    assert storage_path_for(youtube, variant) == storage_path


def _delete_download_stored_at(upload_root, storage_path) -> bool:
    return delete_youtube_download_files(
        make_youtube(download_storage_path=storage_path),
        upload_root=upload_root,
        file_delete_retry_delay_seconds=0,
    )


@pytest.mark.parametrize("stored_path", STORED_PATHS_OF_THE_INSIDE_FILE)
def test_delete_youtube_download_files_deletes_only_the_file_inside_the_upload_root(
    tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)
    before = tree.files()

    assert _delete_download_stored_at(tree.root, stored_path(tree)) is True

    before.pop("uploads/assets/youtube/inside.mp4")
    assert tree.files() == before


@pytest.mark.parametrize("stored_path", STORED_PATHS_OUTSIDE_THE_ROOT)
def test_delete_youtube_download_files_deletes_no_file_outside_the_upload_root(
    tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)
    before = tree.files()

    assert _delete_download_stored_at(tree.root, stored_path(tree)) is False

    assert tree.files() == before


@pytest.mark.parametrize("stored_path", STORED_PATHS_WITH_NUL)
def test_delete_youtube_download_files_refuses_a_nul_character(tmp_path, stored_path):
    tree = build_upload_tree(tmp_path)
    before = tree.files()

    assert _delete_download_stored_at(tree.root, stored_path) is False

    assert tree.files() == before


@pytest.mark.parametrize(
    "stored_path",
    [
        pytest.param("assets/youtube/missing.mp4", id="missing-file"),
        pytest.param("assets/folder", id="directory"),
        pytest.param(".", id="upload-root"),
        pytest.param("", id="empty"),
        pytest.param(None, id="unset"),
    ],
)
def test_delete_youtube_download_files_deletes_only_regular_files(
    tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)
    before = tree.files()

    assert _delete_download_stored_at(tree.root, stored_path) is False

    assert tree.files() == before
    assert tree.directory.is_dir()


def test_delete_youtube_download_files_checks_every_stored_path_on_its_own(tmp_path):
    tree = build_upload_tree(tmp_path)
    audio = tree.root / "assets" / "youtube" / "audio.m4a"
    audio.write_bytes(b"audio")
    before = tree.files()
    youtube = make_youtube(
        download_storage_path="../outside.mp4",
        download_audio_storage_path="assets/youtube/audio.m4a",
        download_video_storage_path=str(tree.sibling),
    )

    deleted = delete_youtube_download_files(
        youtube, upload_root=tree.root, file_delete_retry_delay_seconds=0
    )

    assert deleted is True
    before.pop("uploads/assets/youtube/audio.m4a")
    assert tree.files() == before


def test_delete_youtube_download_files_deletes_no_file_through_a_directory_link_that_leaves_the_upload_root(
    tmp_path,
):
    tree = build_upload_tree(tmp_path)
    link_directory(tree.outside_directory, tree.root / "assets" / "linked")
    before = tree.files()

    assert _delete_download_stored_at(tree.root, "assets/linked/secret.mp4") is False

    assert tree.files() == before
    assert (tree.root / "assets" / "linked" / "secret.mp4").exists()


def test_delete_youtube_download_files_deletes_no_file_through_a_file_symlink_that_leaves_the_upload_root(
    tmp_path,
):
    tree = build_upload_tree(tmp_path)
    link = tree.root / "assets" / "youtube" / "linked.mp4"
    link_file(tree.outside, link)
    before = tree.files()

    assert _delete_download_stored_at(tree.root, "assets/youtube/linked.mp4") is False

    assert tree.files() == before
    assert link.is_symlink()


def test_delete_youtube_download_files_deletes_the_file_behind_a_directory_link_that_stays_inside(
    tmp_path,
):
    tree = build_upload_tree(tmp_path)
    link_directory(tree.inside.parent, tree.root / "assets" / "alias")
    before = tree.files()

    assert _delete_download_stored_at(tree.root, "assets/alias/inside.mp4") is True

    before.pop("uploads/assets/youtube/inside.mp4")
    assert tree.files() == before


@pytest.mark.parametrize("stored_path", STORED_PATHS_OF_THE_INSIDE_FILE)
def test_delete_youtube_download_files_deletes_the_same_paths_under_a_linked_upload_root(
    tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)
    linked_root = tmp_path / "linked_uploads"
    link_directory(tree.root, linked_root)
    before = tree.files()

    assert _delete_download_stored_at(linked_root, stored_path(tree)) is True

    before.pop("uploads/assets/youtube/inside.mp4")
    assert tree.files() == before


@pytest.mark.parametrize("stored_path", STORED_PATHS_OUTSIDE_THE_ROOT)
def test_delete_youtube_download_files_refuses_the_same_paths_under_a_linked_upload_root(
    tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)
    linked_root = tmp_path / "linked_uploads"
    link_directory(tree.root, linked_root)
    before = tree.files()

    assert _delete_download_stored_at(linked_root, stored_path(tree)) is False

    assert tree.files() == before


def test_delete_youtube_download_files_accepts_a_relative_upload_root(
    tmp_path, monkeypatch
):
    tree = build_upload_tree(tmp_path)
    monkeypatch.chdir(tmp_path)
    before = tree.files()

    assert _delete_download_stored_at(Path("uploads"), "../outside.mp4") is False
    assert tree.files() == before

    assert (
        _delete_download_stored_at(Path("uploads"), "assets/youtube/inside.mp4") is True
    )
    before.pop("uploads/assets/youtube/inside.mp4")
    assert tree.files() == before


@WINDOWS_ONLY
def test_delete_youtube_download_files_joins_the_stored_path_onto_the_upload_root_as_given(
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

    assert (
        _delete_download_stored_at(linked_root, "../uploads/assets/youtube/inside.mp4")
        is False
    )
    assert tree.files() == before

    # A drive-relative path replaces a relative root that has no drive letter.
    monkeypatch.chdir(tmp_path)
    drive_relative = f"{tree.root.drive}assets\\youtube\\inside.mp4"
    assert _delete_download_stored_at(Path("uploads"), drive_relative) is False
    assert tree.files() == before

    assert (
        _delete_download_stored_at(
            linked_root, "../linked_uploads/assets/youtube/inside.mp4"
        )
        is True
    )
    before.pop("uploads/assets/youtube/inside.mp4")
    assert tree.files() == before


def test_delete_youtube_download_files_uses_the_configured_upload_root_by_default(
    tmp_path, monkeypatch
):
    tree = build_upload_tree(tmp_path)
    monkeypatch.setattr(config.files, "upload_path", str(tree.root))
    before = tree.files()
    outside = make_youtube(download_storage_path="../outside.mp4")
    inside = make_youtube(download_storage_path="assets/youtube/inside.mp4")

    assert delete_youtube_download_files(outside) is False
    assert tree.files() == before

    assert delete_youtube_download_files(inside, upload_root=None) is True
    before.pop("uploads/assets/youtube/inside.mp4")
    assert tree.files() == before


def test_delete_youtube_download_files_replaces_an_empty_upload_root_with_the_configured_one(
    tmp_path, monkeypatch
):
    tree = build_upload_tree(tmp_path)
    monkeypatch.setattr(config.files, "upload_path", str(tree.root))
    before = tree.files()

    assert _delete_download_stored_at("", "assets/youtube/inside.mp4") is True

    before.pop("uploads/assets/youtube/inside.mp4")
    assert tree.files() == before


def test_delete_youtube_download_files_reads_the_configured_upload_root_on_every_call(
    tmp_path, monkeypatch
):
    first = build_upload_tree(tmp_path / "first")
    second = build_upload_tree(tmp_path / "second")
    youtube = make_youtube(download_storage_path="assets/youtube/inside.mp4")

    monkeypatch.setattr(config.files, "upload_path", str(first.root))
    assert delete_youtube_download_files(youtube) is True
    monkeypatch.setattr(config.files, "upload_path", str(second.root))
    assert delete_youtube_download_files(youtube) is True

    assert not first.inside.exists()
    assert not second.inside.exists()


def test_delete_youtube_download_files_falls_back_to_the_working_directory(
    tmp_path, monkeypatch
):
    # An empty ``upload_path`` leaves no upload root, and the working directory is used.
    tree = build_upload_tree(tmp_path)
    monkeypatch.setattr(config.files, "upload_path", "")
    monkeypatch.chdir(tree.root)
    before = tree.files()

    assert (
        delete_youtube_download_files(
            make_youtube(download_storage_path="../outside.mp4")
        )
        is False
    )
    assert tree.files() == before

    assert (
        delete_youtube_download_files(
            make_youtube(download_storage_path="assets/youtube/inside.mp4")
        )
        is True
    )
    before.pop("uploads/assets/youtube/inside.mp4")
    assert tree.files() == before


def test_delete_youtube_download_files_uses_the_working_directory_without_any_upload_root(
    tmp_path, monkeypatch
):
    # ``config.data_path`` always names a directory, so the configuration gives no
    # upload root only when ``resolve_upload_path`` returns ``None``.
    tree = build_upload_tree(tmp_path)
    monkeypatch.setattr(
        FileConfig, "resolve_upload_path", lambda self, data_path: None
    )
    monkeypatch.chdir(tree.root)
    before = tree.files()

    assert (
        delete_youtube_download_files(
            make_youtube(download_storage_path="../outside.mp4")
        )
        is False
    )
    assert tree.files() == before

    assert (
        delete_youtube_download_files(
            make_youtube(download_storage_path="assets/youtube/inside.mp4")
        )
        is True
    )
    before.pop("uploads/assets/youtube/inside.mp4")
    assert tree.files() == before
