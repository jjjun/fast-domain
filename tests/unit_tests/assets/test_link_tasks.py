from fast_domain.assets.tasks.assets.link import check_sites, sync_screenshots


def test_check_sites_uses_default_limit_for_mode_execution(monkeypatch):
    captured = {}

    def fake_execute_balanced(*, limit, force=False):
        captured.update({"limit": limit, "force": force})
        return {"mode": "balanced", "ok_count": 0, "redirect_count": 0, "error_count": 0, "skipped_count": 0, "results": []}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.link._execute_check_link_sites_balanced",
        fake_execute_balanced,
    )

    result = check_sites.body(None)

    assert captured == {"limit": 50, "force": False}
    assert result["ok_count"] == 0


def test_sync_screenshots_uses_default_limit_for_mode_execution(monkeypatch):
    captured = {}

    def fake_execute_sync_link_screenshots(*, mode="new", asset_ids=None, limit=None, force=False):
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
        "mode": "new",
        "asset_ids": None,
        "limit": 50,
        "force": False,
    }
    assert result == {"synced_count": 0}
