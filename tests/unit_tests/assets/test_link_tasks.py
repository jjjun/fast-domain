from fast_domain.assets.tasks.assets.link import (
    check_sites,
    check_sites_failed,
    sync_screenshots,
    sync_screenshots_failed,
)


def test_check_sites_failed_uses_failed_mode_with_limit(monkeypatch):
    captured = {}

    def fake_execute(
        *,
        mode,
        asset_ids=None,
        limit=None,
        force=False,
        retry_after_days=None,
        max_retries=None,
    ):
        captured.update(
            {
                "mode": mode,
                "limit": limit,
                "retry_after_days": retry_after_days,
                "max_retries": max_retries,
                "force": force,
            }
        )
        return {
            "mode": mode,
            "ok_count": 0,
            "redirect_count": 0,
            "error_count": 0,
            "skipped_count": 0,
            "results": [],
        }

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.link._execute_check_link_sites",
        fake_execute,
    )

    check_sites_failed.body(None, retry_after_days=3, max_retries=2, force=True)

    assert captured == {
        "mode": "failed",
        "limit": 30,
        "retry_after_days": 3,
        "max_retries": 2,
        "force": True,
    }


def test_sync_screenshots_failed_uses_failed_mode_with_retry_policy(monkeypatch):
    captured = {}

    def fake_execute(
        *,
        mode,
        asset_ids=None,
        limit=None,
        force=False,
        retry_after_days=None,
        max_retries=None,
    ):
        captured.update(
            {
                "mode": mode,
                "limit": limit,
                "retry_after_days": retry_after_days,
                "max_retries": max_retries,
                "force": force,
            }
        )
        return {
            "mode": mode,
            "synced_count": 0,
            "failed_count": 0,
            "skipped_count": 0,
            "results": [],
        }

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.link._execute_sync_link_screenshots",
        fake_execute,
    )

    sync_screenshots_failed.body(None, retry_after_days=4, max_retries=1, force=True)

    assert captured == {
        "mode": "failed",
        "limit": 30,
        "retry_after_days": 4,
        "max_retries": 1,
        "force": True,
    }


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


def test_check_sites_with_explicit_mode_uses_mode_execution(monkeypatch):
    captured = {}

    def fake_execute(
        *,
        mode,
        asset_ids=None,
        limit=None,
        force=False,
        retry_after_days=None,
        max_retries=None,
    ):
        captured.update({"mode": mode, "limit": limit, "force": force})
        return {
            "mode": mode,
            "ok_count": 0,
            "redirect_count": 0,
            "error_count": 0,
            "skipped_count": 0,
            "results": [],
        }

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.link._execute_check_link_sites",
        fake_execute,
    )

    result = check_sites.body(None, mode="stale", limit=12, force=True)

    assert captured == {"mode": "stale", "limit": 12, "force": True}
    assert result["mode"] == "stale"


def test_check_sites_with_asset_ids_uses_explicit_id_execution(monkeypatch):
    captured = {}

    def fake_execute(
        *,
        mode,
        asset_ids=None,
        limit=None,
        force=False,
        retry_after_days=None,
        max_retries=None,
        source="cron",
    ):
        captured.update(
            {"mode": mode, "asset_ids": asset_ids, "force": force, "source": source}
        )
        return {
            "mode": mode,
            "ok_count": 0,
            "redirect_count": 0,
            "error_count": 0,
            "skipped_count": 0,
            "results": [],
        }

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.link._execute_check_link_sites",
        fake_execute,
    )

    check_sites.body(None, asset_ids="7,8", mode="bogus", force=True)

    assert captured == {
        "mode": "all",
        "asset_ids": [7, 8],
        "force": True,
        "source": "api",
    }


def test_check_sites_rejects_invalid_mode():
    try:
        check_sites.body(None, mode="bogus")
    except ValueError as exc:
        assert "mode must be one of" in str(exc)
    else:
        raise AssertionError("Expected invalid mode to raise ValueError")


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


def test_sync_screenshots_with_explicit_mode_uses_mode_execution(monkeypatch):
    captured = {}

    def fake_execute(
        *,
        mode,
        asset_ids=None,
        limit=None,
        force=False,
        retry_after_days=None,
        max_retries=None,
    ):
        captured.update({"mode": mode, "limit": limit, "force": force})
        return {
            "mode": mode,
            "synced_count": 0,
            "failed_count": 0,
            "skipped_count": 0,
            "results": [],
        }

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.link._execute_sync_link_screenshots",
        fake_execute,
    )

    result = sync_screenshots.body(None, mode="all", limit=9, force=True)

    assert captured == {"mode": "all", "limit": 9, "force": True}
    assert result["mode"] == "all"


def test_sync_screenshots_with_asset_ids_ignores_invalid_mode(monkeypatch):
    captured = {}

    def fake_execute(
        *,
        mode,
        asset_ids=None,
        limit=None,
        force=False,
        source="cron",
    ):
        captured.update(
            {"mode": mode, "asset_ids": asset_ids, "limit": limit, "force": force, "source": source}
        )
        return {"mode": mode, "synced_count": 0, "failed_count": 0, "skipped_count": 0, "results": []}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.link._execute_sync_link_screenshots",
        fake_execute,
    )

    sync_screenshots.body(None, asset_ids="7,8", mode="bogus")

    assert captured == {
        "mode": "all",
        "asset_ids": [7, 8],
        "limit": None,
        "force": False,
        "source": "api",
    }
