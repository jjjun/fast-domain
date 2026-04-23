from fast_domain.assets.tasks.assets.link import check_sites, sync_screenshots


def test_check_sites_uses_default_limit_for_mode_execution(monkeypatch):
    captured = {}

    def fake_execute_check_link_sites(*, mode="unknown", asset_ids=None, limit=None, force=False):
        captured.update(
            {
                "mode": mode,
                "asset_ids": asset_ids,
                "limit": limit,
                "force": force,
            }
        )
        return {"ok_count": 0}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.link._execute_check_link_sites",
        fake_execute_check_link_sites,
    )

    result = check_sites.body(None)

    assert captured == {
        "mode": "unknown",
        "asset_ids": None,
        "limit": 50,
        "force": False,
    }
    assert result == {"ok_count": 0}


def test_sync_screenshots_uses_default_limit_for_mode_execution(monkeypatch):
    captured = {}

    def fake_execute_sync_link_screenshots(*, mode="none", asset_ids=None, limit=None, force=False):
        captured.update(
            {
                "mode": mode,
                "asset_ids": asset_ids,
                "limit": limit,
                "force": force,
            }
        )
        return {"synced_count": 0}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.link._execute_sync_link_screenshots",
        fake_execute_sync_link_screenshots,
    )

    result = sync_screenshots.body(None)

    assert captured == {
        "mode": "none",
        "asset_ids": None,
        "limit": 50,
        "force": False,
    }
    assert result == {"synced_count": 0}
