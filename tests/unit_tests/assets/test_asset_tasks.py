import pytest

from fast_domain.assets.tasks.assets import purge_assets, restore_assets


def test_purge_assets_task_exposes_tracking_and_api_flags():
    assert purge_assets.should_track is True
    assert purge_assets.api_enabled is True


def test_purge_assets_task_delegates_to_execute_helper(monkeypatch):
    captured = {}

    def fake_execute_purge_assets(*, limit=None):
        captured["limit"] = limit
        return {"purged_count": 1}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets._execute_purge_assets",
        fake_execute_purge_assets,
    )

    result = purge_assets.body(None, limit=7)

    assert captured["limit"] == 7
    assert result == {"purged_count": 1}


def test_restore_assets_task_exposes_tracking_and_api_flags():
    assert restore_assets.should_track is True
    assert restore_assets.api_enabled is True


def test_restore_assets_task_delegates_to_execute_helper(monkeypatch):
    captured = {}

    def fake_execute_restore_assets(asset_ids):
        captured["asset_ids"] = asset_ids
        return {"restored_count": 2}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets._execute_restore_assets",
        fake_execute_restore_assets,
    )

    result = restore_assets.body(None, asset_ids="1, 2")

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
        "fast_domain.assets.tasks.assets._execute_restore_assets",
        fake_execute_restore_assets,
    )

    restore_assets.body(None, asset_ids=raw_value)

    assert captured["asset_ids"] == expected


@pytest.mark.parametrize("raw_value", ["", " ", ",", "0", "-1", "a"])
def test_restore_assets_task_rejects_invalid_asset_ids(raw_value):
    with pytest.raises(ValueError):
        restore_assets.body(None, asset_ids=raw_value)
