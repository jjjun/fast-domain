from fast_domain.assets.tasks.assets.link import check_failed_sites, check_sites, sync_screenshots


def test_check_failed_sites_uses_failed_mode_with_limit(monkeypatch):
    captured = {}

    def fake_execute(*, mode, asset_ids=None, limit=None, force=False):
        captured.update({"mode": mode, "limit": limit})
        return {"mode": mode, "ok_count": 0, "redirect_count": 0, "error_count": 0, "skipped_count": 0, "results": []}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.link._execute_check_link_sites",
        fake_execute,
    )

    check_failed_sites.body(None)

    assert captured == {"mode": "failed", "limit": 30}


def test_check_sites_uses_default_limit_for_mode_execution(monkeypatch):
    captured = {}

    def fake_execute_balanced(*, limit, force=False):
        captured.update({"limit": limit, "force": force})
        return {"mode": "balanced", "processed_count": 0, "failed_count": 0, "skipped_count": 0, "ok_count": 0, "redirect_count": 0, "results": []}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.link._execute_check_link_sites_balanced",
        fake_execute_balanced,
    )

    result = check_sites.body(None)

    assert captured == {"limit": 50, "force": False}
    assert result["processed_count"] == 0


def test_sync_screenshots_uses_default_limit_for_mode_execution(monkeypatch):
    captured = {}

    def fake_execute_balanced(*, limit, force=False):
        captured.update({"limit": limit, "force": force})
        return {"mode": "balanced", "processed_count": 0, "failed_count": 0, "skipped_count": 0, "results": []}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.link._execute_sync_link_screenshots_balanced",
        fake_execute_balanced,
    )

    result = sync_screenshots.body(None)

    assert captured == {"limit": 50, "force": False}
    assert result["processed_count"] == 0
