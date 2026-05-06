from contextlib import contextmanager
from datetime import datetime, timedelta

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.tasks.assets.lifecycle import (
    _execute_purge_assets,
    _execute_restore_assets,
    _list_deleted_assets,
    purge,
)
from tests.fixtures.assets import make_test_asset_item


def test_execute_purge_assets_purges_soft_deleted_asset_via_task_wiring(
    db_test,
    monkeypatch,
    tmp_path,
):
    from fast_domain.config import config

    original_upload_path = config.files.upload_path

    @contextmanager
    def fake_session():
        yield db_test

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle._db_manager.get_sync_session",
        fake_session,
    )

    config.files.upload_path = str(tmp_path)

    asset = make_test_asset_item(
        title="stale-link",
        type=AssetType.LINK,
        storage_path="",
    )
    db_test.add(asset)
    db_test.flush()
    asset.deleted_at = datetime.now() - timedelta(days=5)
    db_test.commit()

    try:
        result = _execute_purge_assets()
    finally:
        config.files.upload_path = original_upload_path

    assert result["purged_count"] == 1
    assert result["results"] == [
        {
            "asset_id": asset.id,
            "status": "purged",
            "file_deleted": False,
        }
    ]
    assert db_test.get(AssetItemModel, asset.id) is None


def test_execute_purge_assets_invokes_configured_relation_cleanup(
    db_test,
    monkeypatch,
):
    from fast_domain.config import config

    calls = []
    original_cleanup = config.assets.purge_relation_cleanup

    @contextmanager
    def fake_transaction():
        yield db_test

    def cleanup(session, asset_id):
        calls.append((session, asset_id))

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle._db_manager.get_sync_session",
        fake_transaction,
    )

    asset = make_test_asset_item(
        title="cleanup-target",
        type=AssetType.LINK,
        storage_path="",
    )
    db_test.add(asset)
    db_test.flush()
    asset.deleted_at = datetime.now() - timedelta(days=5)
    db_test.commit()

    config.assets.purge_relation_cleanup = cleanup

    try:
        result = _execute_purge_assets(limit=1)
    finally:
        config.assets.purge_relation_cleanup = original_cleanup

    assert result["purged_count"] == 1
    assert len(calls) == 1
    assert calls[0][0] is db_test
    assert calls[0][1] == asset.id


def test_purge_task_parses_string_numeric_options(db_test, monkeypatch, tmp_path):
    from fast_domain.config import config

    original_upload_path = config.files.upload_path

    @contextmanager
    def fake_session():
        yield db_test

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle._db_manager.get_sync_session",
        fake_session,
    )

    config.files.upload_path = str(tmp_path)

    purge_target = make_test_asset_item(
        title="purge-target",
        type=AssetType.LINK,
        storage_path="",
    )
    extra_target = make_test_asset_item(
        title="extra-target",
        type=AssetType.LINK,
        storage_path="",
    )
    db_test.add_all([purge_target, extra_target])
    db_test.flush()
    purge_target.deleted_at = datetime.now() - timedelta(days=1)
    extra_target.deleted_at = datetime.now() - timedelta(days=1)
    db_test.commit()

    try:
        result = purge(None, limit="1", retention_days="0")
    finally:
        config.files.upload_path = original_upload_path

    assert result["retention_days"] == 0
    assert result["purged_count"] == 1


def test_execute_restore_assets_restores_soft_deleted_asset_via_task_wiring(
    db_test,
    monkeypatch,
):
    @contextmanager
    def fake_session():
        yield db_test

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle._db_manager.get_sync_session",
        fake_session,
    )

    asset = make_test_asset_item(
        title="restore-target",
        type=AssetType.LINK,
        storage_path="",
    )
    db_test.add(asset)
    db_test.flush()
    asset.soft_delete()
    db_test.commit()

    result = _execute_restore_assets([asset.id])

    assert result["restored_count"] == 1
    assert result["results"] == [
        {
            "asset_id": asset.id,
            "status": "restored",
        }
    ]
    restored_asset = db_test.get(AssetItemModel, asset.id)
    assert restored_asset is not None
    assert restored_asset.is_deleted is False


def test_execute_restore_assets_skips_active_asset(
    db_test,
    monkeypatch,
):
    @contextmanager
    def fake_session():
        yield db_test

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle._db_manager.get_sync_session",
        fake_session,
    )

    asset = make_test_asset_item(
        title="active-asset",
        type=AssetType.LINK,
        storage_path="",
    )
    db_test.add(asset)
    db_test.commit()

    result = _execute_restore_assets([asset.id])

    assert result["restored_count"] == 0
    assert result["results"] == [
        {
            "asset_id": asset.id,
            "status": "skipped_not_deleted",
        }
    ]


def test_list_deleted_assets_returns_deleted_assets_sorted_by_deleted_at_desc(
    db_test,
    monkeypatch,
):
    @contextmanager
    def fake_transaction():
        yield db_test

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle.get_reusable_sync_transaction",
        fake_transaction,
    )

    older_asset = make_test_asset_item(
        title="older-deleted",
        type=AssetType.LINK,
        storage_path="",
    )
    newer_asset = make_test_asset_item(
        title="newer-deleted",
        type=AssetType.IMAGE,
        storage_path="",
    )
    active_asset = make_test_asset_item(
        title="active-asset",
        type=AssetType.LINK,
        storage_path="",
    )
    db_test.add_all([older_asset, newer_asset, active_asset])
    db_test.flush()
    older_asset.deleted_at = datetime.now() - timedelta(days=2)
    newer_asset.deleted_at = datetime.now() - timedelta(days=1)
    db_test.commit()

    result = _list_deleted_assets()

    assert [asset["id"] for asset in result] == [newer_asset.id, older_asset.id]
    assert [asset["title"] for asset in result] == ["newer-deleted", "older-deleted"]
    assert all(asset["deleted_at"] for asset in result)


def test_list_deleted_assets_materializes_values_before_transaction_closes(
    db_test,
    monkeypatch,
):
    @contextmanager
    def fake_transaction():
        try:
            yield db_test
            db_test.commit()
        finally:
            db_test.expunge_all()
            db_test.close()

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle.get_reusable_sync_transaction",
        fake_transaction,
    )

    asset = make_test_asset_item(
        title="detached-safe",
        type=AssetType.LINK,
        storage_path="",
    )
    db_test.add(asset)
    db_test.flush()
    asset.soft_delete()
    expected_id = asset.id
    db_test.commit()

    result = _list_deleted_assets()

    assert len(result) == 1
    assert result[0]["id"] == expected_id
    assert result[0]["title"] == "detached-safe"
    assert result[0]["type"] == AssetType.LINK.value
    assert result[0]["deleted_at"]
