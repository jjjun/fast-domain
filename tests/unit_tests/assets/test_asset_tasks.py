import pytest

from fast_domain.assets.tasks.assets import purge, restore, verify, verify_failed


def test_purge_assets_task_exposes_tracking_and_api_flags():
    assert purge.should_track is True
    assert purge.api_enabled is True


def test_purge_assets_task_delegates_to_execute_helper(monkeypatch):
    captured = {}

    def fake_execute_purge_assets(*, limit=None, asset_ids=None, retention_days=None):
        captured["limit"] = limit
        captured["asset_ids"] = asset_ids
        captured["retention_days"] = retention_days
        return {"purged_count": 1}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle._execute_purge_assets",
        fake_execute_purge_assets,
    )

    result = purge.body(None, limit=7)

    assert captured["limit"] == 7
    assert captured["asset_ids"] is None
    assert captured["retention_days"] is None
    assert result == {"purged_count": 1}


def test_purge_assets_task_parses_asset_ids_and_retention_days(monkeypatch):
    captured = {}

    def fake_execute_purge_assets(*, limit=None, asset_ids=None, retention_days=None):
        captured["limit"] = limit
        captured["asset_ids"] = asset_ids
        captured["retention_days"] = retention_days
        return {"purged_count": 1, "results": []}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle._execute_purge_assets",
        fake_execute_purge_assets,
    )

    result = purge.body(None, asset_ids="5, 8", retention_days=0)

    assert captured == {
        "limit": None,
        "asset_ids": [5, 8],
        "retention_days": 0,
    }
    assert result == {"purged_count": 1, "results": []}


def test_restore_assets_task_exposes_tracking_and_api_flags():
    assert restore.should_track is True
    assert restore.api_enabled is True


def test_restore_assets_task_delegates_to_execute_helper(monkeypatch):
    captured = {}

    def fake_execute_restore_assets(asset_ids):
        captured["asset_ids"] = asset_ids
        return {"restored_count": 2}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle._execute_restore_assets",
        fake_execute_restore_assets,
    )

    result = restore.body(None, asset_ids="1, 2")

    assert captured["asset_ids"] == [1, 2]
    assert result == {"restored_count": 2}


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("1", [1]),
        ("1,2,3", [1, 2, 3]),
        ("1, 2 , 3", [1, 2, 3]),
    ],
)
def test_restore_assets_task_parses_asset_ids(monkeypatch, raw_value, expected):
    captured = {}

    def fake_execute_restore_assets(asset_ids):
        captured["asset_ids"] = asset_ids
        return {"restored_count": len(asset_ids)}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle._execute_restore_assets",
        fake_execute_restore_assets,
    )

    restore.body(None, asset_ids=raw_value)

    assert captured["asset_ids"] == expected


@pytest.mark.parametrize("raw_value", ["", " ", ",", "0", "-1", "a"])
def test_restore_assets_task_rejects_invalid_asset_ids(raw_value):
    with pytest.raises(ValueError):
        restore.body(None, asset_ids=raw_value)


def test_restore_assets_task_uses_interactive_selection_when_asset_ids_missing(monkeypatch):
    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle.sys.stdin.isatty",
        lambda: True,
    )
    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle._select_deleted_asset_ids",
        lambda: [5, 8],
    )
    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle._execute_restore_assets",
        lambda asset_ids: {"requested_ids": asset_ids, "restored_count": len(asset_ids)},
    )

    result = restore.body(None)

    assert result == {"requested_ids": [5, 8], "restored_count": 2}


def test_restore_assets_task_returns_empty_result_when_interactive_selection_cancelled(monkeypatch):
    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle.sys.stdin.isatty",
        lambda: True,
    )
    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle._select_deleted_asset_ids",
        lambda: [],
    )

    result = restore.body(None)

    assert result == {"requested_ids": [], "restored_count": 0, "results": []}


def test_restore_assets_task_requires_asset_ids_in_non_interactive_mode(monkeypatch):
    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle.sys.stdin.isatty",
        lambda: False,
    )

    with pytest.raises(ValueError, match="asset_ids is required in non-interactive mode"):
        restore.body(None)


def test_verify_assets_task_exposes_tracking_and_api_flags():
    assert verify.should_track is True
    assert verify.api_enabled is True


def test_verify_assets_task_with_asset_ids_bypasses_balanced(monkeypatch):
    captured = {}

    def fake_execute_verify_assets(asset_ids=None, *, limit=None, mode="new", source="scheduled"):
        captured["asset_ids"] = asset_ids
        captured["source"] = source
        return {"verified_count": 1}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.verification._execute_verify_assets",
        fake_execute_verify_assets,
    )

    result = verify.body(None, asset_ids="3,4")

    assert captured["asset_ids"] == [3, 4]
    assert captured["source"] == "manual"
    assert result == {"verified_count": 1}


def test_verify_assets_task_without_asset_ids_uses_balanced(monkeypatch):
    captured = {}

    def fake_execute_balanced(*, limit, source="scheduled"):
        captured["limit"] = limit
        captured["source"] = source
        return {"mode": "balanced", "processed_count": 0, "failed_count": 0, "results": [], "requested_ids": []}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.verification._execute_verify_assets_balanced",
        fake_execute_balanced,
    )

    verify.body(None)

    assert captured["limit"] == 100
    assert captured["source"] == "manual"


def test_verify_assets_task_with_explicit_limit_passes_to_balanced(monkeypatch):
    captured = {}

    def fake_execute_balanced(*, limit, source="scheduled"):
        captured["limit"] = limit
        return {"mode": "balanced", "processed_count": 0, "failed_count": 0, "results": [], "requested_ids": []}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.verification._execute_verify_assets_balanced",
        fake_execute_balanced,
    )

    verify.body(None, limit=50)

    assert captured["limit"] == 50


def test_verify_assets_task_with_explicit_mode_uses_mode_execution(monkeypatch):
    captured = {}

    def fake_execute_verify_assets(
        asset_ids=None,
        *,
        limit=None,
        mode="new",
        source="scheduled",
        retry_after_days=None,
        max_retries=None,
        force=False,
    ):
        captured.update({"asset_ids": asset_ids, "mode": mode, "limit": limit, "source": source})
        return {"mode": mode, "verified_count": 0, "failed_count": 0, "results": []}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.verification._execute_verify_assets",
        fake_execute_verify_assets,
    )

    result = verify.body(None, mode="stale", limit=25)

    assert captured == {
        "asset_ids": None,
        "mode": "stale",
        "limit": 25,
        "source": "manual",
    }
    assert result["mode"] == "stale"


def test_verify_assets_task_rejects_invalid_mode():
    with pytest.raises(ValueError, match="mode must be one of"):
        verify.body(None, mode="bogus")


def test_verify_failed_uses_failed_mode_with_retry_policy(monkeypatch):
    captured = {}

    def fake_execute_verify_assets(
        asset_ids=None,
        *,
        limit=None,
        mode="new",
        source="scheduled",
        retry_after_days=None,
        max_retries=None,
        force=False,
    ):
        captured.update(
            {
                "asset_ids": asset_ids,
                "mode": mode,
                "limit": limit,
                "source": source,
                "retry_after_days": retry_after_days,
                "max_retries": max_retries,
                "force": force,
            }
        )
        return {"mode": mode, "failed_count": 0, "results": []}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.verification._execute_verify_assets",
        fake_execute_verify_assets,
    )

    verify_failed.body(None, retry_after_days=5, max_retries=2, force=True)

    assert captured == {
        "asset_ids": None,
        "mode": "failed",
        "limit": 50,
        "source": "arq-cron",
        "retry_after_days": 5,
        "max_retries": 2,
        "force": True,
    }


def test_verify_assets_task_has_cron_schedule():
    assert verify.arq_cron is not None


def test_select_deleted_asset_ids_prompts_until_valid(monkeypatch):
    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.lifecycle._list_deleted_assets",
        lambda: [
            {"id": 10, "title": "first", "type": "link", "deleted_at": "2026-03-14T00:00:00"},
            {"id": 11, "title": "second", "type": "image", "deleted_at": "2026-03-14T01:00:00"},
        ],
    )
    responses = iter(["3", "1, 2"])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))

    from fast_domain.assets.tasks.assets.lifecycle import _select_deleted_asset_ids

    assert _select_deleted_asset_ids() == [10, 11]


# ── Issue #073: session type regression ──────────────────────────────────────
# These tests verify that _execute_purge_assets, _execute_restore_assets, and
# _execute_sync_youtube_thumbnails use _db_manager.get_sync_session() (which
# allows per-item commit) rather than get_reusable_sync_transaction() (which
# wraps the entire block in a single transaction and breaks on inner commits).


def test_execute_purge_assets_uses_plain_session_not_transaction(monkeypatch):
    """_execute_purge_assets must use get_sync_session, not get_reusable_sync_transaction."""
    from contextlib import contextmanager
    from unittest.mock import MagicMock, patch

    session = MagicMock()
    entered_via_sync_session = []

    @contextmanager
    def fake_get_sync_session():
        entered_via_sync_session.append(True)
        yield session

    with patch("fast_domain.assets.tasks.assets.lifecycle._db_manager") as mock_db_manager:
        mock_db_manager.get_sync_session.side_effect = fake_get_sync_session

        service_mock = MagicMock()
        service_mock.retention_days = 30
        service_mock.purge_candidates.return_value = []

        with patch("fast_domain.assets.tasks.assets.lifecycle.AssetPurgeService", return_value=service_mock):
            from fast_domain.assets.tasks.assets.lifecycle import _execute_purge_assets
            _execute_purge_assets()

    assert entered_via_sync_session, "_db_manager.get_sync_session() was not called"
    mock_db_manager.get_sync_session.assert_called_once()


def test_execute_restore_assets_uses_plain_session_not_transaction(monkeypatch):
    """_execute_restore_assets must use get_sync_session, not get_reusable_sync_transaction."""
    from contextlib import contextmanager
    from unittest.mock import MagicMock, patch

    session = MagicMock()
    entered_via_sync_session = []

    @contextmanager
    def fake_get_sync_session():
        entered_via_sync_session.append(True)
        yield session

    with patch("fast_domain.assets.tasks.assets.lifecycle._db_manager") as mock_db_manager:
        mock_db_manager.get_sync_session.side_effect = fake_get_sync_session

        service_mock = MagicMock()
        service_mock.restore_asset.return_value = MagicMock(status="restored", asset_id=1)

        with patch("fast_domain.assets.tasks.assets.lifecycle.AssetRestoreService", return_value=service_mock):
            from fast_domain.assets.tasks.assets.lifecycle import (
                _execute_restore_assets,
            )
            _execute_restore_assets([1])

    assert entered_via_sync_session, "_db_manager.get_sync_session() was not called"
    mock_db_manager.get_sync_session.assert_called_once()


def test_execute_sync_youtube_thumbnails_uses_plain_session_not_transaction():
    """_execute_sync_youtube_thumbnails must use get_sync_session, not get_reusable_sync_transaction."""
    from contextlib import contextmanager
    from unittest.mock import MagicMock, patch

    session = MagicMock()
    entered_via_sync_session = []

    @contextmanager
    def fake_get_sync_session():
        entered_via_sync_session.append(True)
        yield session

    with patch("fast_domain.assets.tasks.assets.youtube._db_manager") as mock_db_manager:
        mock_db_manager.get_sync_session.side_effect = fake_get_sync_session

        service_mock = MagicMock()
        service_mock.sync_thumbnails.return_value = []

        with patch(
            "fast_domain.assets.services.youtube_thumbnail_sync_service.YoutubeThumbnailSyncService",
            return_value=service_mock,
        ):
            from fast_domain.assets.tasks.assets.youtube import (
                _execute_sync_youtube_thumbnails,
            )
            _execute_sync_youtube_thumbnails()

    assert entered_via_sync_session, "_db_manager.get_sync_session() was not called"
    mock_db_manager.get_sync_session.assert_called_once()
