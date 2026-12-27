"""Which upload root the asset services use when the caller passes none."""

from __future__ import annotations

import copy
import dataclasses
from pathlib import Path
from unittest.mock import Mock

import pytest

from fast_domain.assets.services import (
    asset_purge_service,
    link_screenshot_sync_service,
    youtube_download_cleanup,
    youtube_download_service,
    youtube_thumbnail_sync_service,
)
from fast_domain.assets.services.asset_purge_service import AssetPurgeService
from fast_domain.assets.services.link_screenshot_sync_service import (
    LinkScreenshotSyncService,
)
from fast_domain.assets.services.youtube_download_cleanup import (
    delete_youtube_download_files,
)
from fast_domain.assets.services.youtube_download_service import YoutubeDownloadService
from fast_domain.assets.services.youtube_thumbnail_sync_service import (
    YoutubeThumbnailSyncService,
)
from fast_domain.config import config
from fast_domain.files.config import FileConfig
from tests.fixtures.assets import make_youtube
from tests.fixtures.upload_tree import UploadTree, build_upload_tree


def _purge_service(**kwargs):
    return AssetPurgeService(Mock(), retention_days=3, **kwargs)


def _link_screenshot_service(**kwargs):
    return LinkScreenshotSyncService(Mock(), capture_client=Mock(), **kwargs)


def _youtube_download_service(**kwargs):
    return YoutubeDownloadService(Mock(), **kwargs)


def _youtube_thumbnail_service(**kwargs):
    return YoutubeThumbnailSyncService(Mock(), fetch_client=Mock(), **kwargs)


# The module of each service, how to build the service, and a name for the case.
SERVICE_MODULES = [
    (asset_purge_service, _purge_service, "asset-purge"),
    (link_screenshot_sync_service, _link_screenshot_service, "link-screenshot-sync"),
    (youtube_download_service, _youtube_download_service, "youtube-download"),
    (
        youtube_thumbnail_sync_service,
        _youtube_thumbnail_service,
        "youtube-thumbnail-sync",
    ),
]
SERVICES = [pytest.param(build, id=name) for _, build, name in SERVICE_MODULES]


def _root_of_a_new_service(build):
    return lambda *trees: build().upload_root


def _root_the_download_cleanup_deletes_from(*trees: UploadTree) -> Path:
    """Delete a stored download without naming a root; return the root that lost it."""
    youtube = make_youtube(download_storage_path="assets/youtube/inside.mp4")
    assert delete_youtube_download_files(youtube) is True
    (emptied,) = [tree.root for tree in trees if not tree.inside.exists()]
    return emptied


# Every module that works out a default upload root, with a function that reports
# the default root in use. The function is given the upload trees on disk.
DEFAULT_ROOTS = [
    pytest.param(module, _root_of_a_new_service(build), id=name)
    for module, build, name in SERVICE_MODULES
] + [
    pytest.param(
        youtube_download_cleanup,
        _root_the_download_cleanup_deletes_from,
        id="youtube-download-cleanup",
    )
]


@pytest.mark.parametrize("build", SERVICES)
def test_service_uses_the_configured_upload_path_by_default(
    build, monkeypatch, tmp_path
):
    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "uploads"))

    for service in (build(), build(upload_root=None)):
        assert isinstance(service.upload_root, Path)
        assert service.upload_root == tmp_path / "uploads"


@pytest.mark.parametrize("build", SERVICES)
def test_service_uses_uploads_under_the_data_path_when_no_upload_path_is_set(
    build, monkeypatch, tmp_path
):
    monkeypatch.setattr(config, "data_path", str(tmp_path / "data"))
    monkeypatch.setattr(config.files, "upload_path", None)

    assert build().upload_root == tmp_path / "data" / "uploads"


@pytest.mark.parametrize("build", SERVICES)
def test_service_keeps_a_relative_upload_path_relative(build, monkeypatch):
    monkeypatch.setattr(config.files, "upload_path", "relative/uploads")

    upload_root = build().upload_root

    assert upload_root == Path("relative/uploads")
    assert not upload_root.is_absolute()


@pytest.mark.parametrize("build", SERVICES)
def test_service_falls_back_to_the_working_directory_for_an_empty_upload_path(
    build, monkeypatch
):
    monkeypatch.setattr(config.files, "upload_path", "")

    upload_root = build().upload_root

    assert isinstance(upload_root, Path)
    assert upload_root == Path(".")


@pytest.mark.parametrize("build", SERVICES)
def test_service_falls_back_to_the_working_directory_without_any_upload_root(
    build, monkeypatch
):
    # ``config.data_path`` always names a directory, so the configuration gives no
    # upload root only when ``resolve_upload_path`` returns ``None``.
    monkeypatch.setattr(
        FileConfig, "resolve_upload_path", lambda self, data_path: None
    )

    upload_root = build().upload_root

    assert isinstance(upload_root, Path)
    assert upload_root == Path(".")


@pytest.mark.parametrize("build", SERVICES)
@pytest.mark.parametrize(
    "injected",
    [
        pytest.param(Path("injected"), id="relative-path"),
        pytest.param(Path(""), id="empty-path"),
        pytest.param("injected-as-text", id="text"),
        pytest.param("", id="empty-text"),
    ],
)
def test_service_keeps_an_injected_upload_root_as_given(build, monkeypatch, injected):
    monkeypatch.setattr(config.files, "upload_path", "configured")

    assert build(upload_root=injected).upload_root is injected


@pytest.mark.parametrize("build", SERVICES)
def test_service_reads_the_configured_upload_path_when_it_is_built(
    build, monkeypatch, tmp_path
):
    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "first"))
    first = build()

    monkeypatch.setattr(config.files, "upload_path", str(tmp_path / "second"))
    second = build()

    assert first.upload_root == tmp_path / "first"
    assert second.upload_root == tmp_path / "second"


@pytest.mark.parametrize(("module", "default_root"), DEFAULT_ROOTS)
def test_default_upload_root_comes_from_the_configuration_object_of_the_module(
    module, default_root, monkeypatch, tmp_path
):
    configured = build_upload_tree(tmp_path / "configured")
    replaced = build_upload_tree(tmp_path / "replaced")
    monkeypatch.setattr(config.files, "upload_path", str(configured.root))
    replacement = copy.copy(config)
    replacement.files = dataclasses.replace(
        config.files, upload_path=str(replaced.root)
    )
    monkeypatch.setattr(module, "fast_domain_config", replacement)
    before = configured.files()

    assert default_root(configured, replaced) == replaced.root
    assert configured.files() == before
