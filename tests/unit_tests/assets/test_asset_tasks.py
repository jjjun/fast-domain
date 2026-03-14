from fast_domain.assets.tasks.assets import purge_assets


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
