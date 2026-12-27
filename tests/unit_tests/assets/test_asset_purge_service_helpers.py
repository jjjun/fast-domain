from unittest.mock import Mock

import pytest

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.services.asset_purge_service import (
    STORAGE_PATH_COLUMNS,
    AssetPurgeService,
)
from tests.fixtures.filesystem import stub_locked_unlink
from tests.fixtures.upload_tree import (
    STORED_PATHS_WITH_NUL,
    build_upload_tree,
    fail_resolving,
)


def _session_without_active_references() -> Mock:
    """A session whose queries find no active asset that points to a stored path."""
    session = Mock()
    query = Mock()
    query.filter.return_value.first.return_value = None
    query.join.return_value.filter.return_value.first.return_value = None
    session.query.return_value = query
    return session


def test_storage_path_registry_covers_every_asset_model_column():
    model_classes = [
        mapper.class_
        for mapper in AssetItemModel.registry.mappers
        if mapper.class_.__tablename__.startswith("asset_")
    ]
    model_columns = {
        (model.__tablename__, column.name)
        for model in model_classes
        for column in model.__table__.columns
        if column.name.endswith("storage_path")
    }
    registered_columns = {
        (path_column.model.__tablename__, path_column.column.key)
        for path_column in STORAGE_PATH_COLUMNS
    }

    assert model_columns <= registered_columns


def test_delete_single_file_refuses_paths_outside_upload_root(tmp_path):
    upload_root = tmp_path / "uploads"
    upload_root.mkdir()
    outside_file = tmp_path / "outside.txt"
    outside_file.write_bytes(b"keep")

    service = AssetPurgeService(
        _session_without_active_references(),
        retention_days=3,
        upload_root=upload_root,
    )

    assert service._delete_single_file(str(outside_file)) is False
    assert service._delete_single_file("../outside.txt") is False
    assert outside_file.exists() is True


@pytest.mark.parametrize("stored_path", STORED_PATHS_WITH_NUL)
def test_delete_single_file_refuses_a_nul_character(tmp_path, stored_path):
    tree = build_upload_tree(tmp_path)
    before = tree.files()
    service = AssetPurgeService(
        _session_without_active_references(),
        retention_days=3,
        upload_root=tree.root,
    )

    assert service._delete_single_file(stored_path) is False
    assert tree.files() == before


def test_delete_single_file_deletes_nothing_when_the_path_cannot_be_resolved(
    tmp_path, monkeypatch
):
    tree = build_upload_tree(tmp_path)
    before = tree.files()
    service = AssetPurgeService(
        _session_without_active_references(),
        retention_days=3,
        upload_root=tree.root,
    )
    fail_resolving(monkeypatch, tree.inside)

    assert service._delete_single_file("assets/youtube/inside.mp4") is False
    assert tree.files() == before


@pytest.mark.parametrize("stored_path", ["", None, "assets/youtube/missing.mp4"])
def test_delete_single_file_reports_no_deletion_without_a_stored_file(
    tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)
    before = tree.files()
    service = AssetPurgeService(
        _session_without_active_references(),
        retention_days=3,
        upload_root=tree.root,
    )

    assert service._delete_single_file(stored_path) is False
    assert tree.files() == before


def test_delete_single_file_retries_transient_file_lock(tmp_path, monkeypatch):
    upload_root = tmp_path / "uploads"
    file_path = upload_root / "assets" / "youtube" / "locked.mp4"
    file_path.parent.mkdir(parents=True)
    file_path.write_bytes(b"video")
    attempts = stub_locked_unlink(
        monkeypatch,
        file_path,
        failures=2,
        message="file is temporarily locked",
    )
    service = AssetPurgeService(
        _session_without_active_references(),
        retention_days=3,
        upload_root=upload_root,
        file_delete_retry_delay_seconds=0,
    )

    assert service._delete_single_file("assets/youtube/locked.mp4") is True
    assert len(attempts) == 2
    assert file_path.exists() is False
