from fast_domain.assets.tasks.assets.youtube import sync_thumbnails, sync_thumbnails_failed


def test_sync_thumbnails_uses_default_limit_for_mode_execution(monkeypatch):
    captured = {}

    def fake_execute_balanced(*, limit, force=False):
        captured.update({"limit": limit, "force": force})
        return {"mode": "balanced", "processed_count": 0, "failed_count": 0, "skipped_count": 0, "results": []}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.youtube._execute_sync_youtube_thumbnails_balanced",
        fake_execute_balanced,
    )

    result = sync_thumbnails.body(None)

    assert captured == {"limit": 100, "force": False}
    assert result["processed_count"] == 0


def test_sync_thumbnails_with_explicit_mode_uses_mode_execution(monkeypatch):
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
        "fast_domain.assets.tasks.assets.youtube._execute_sync_youtube_thumbnails",
        fake_execute,
    )

    result = sync_thumbnails.body(None, mode="new", limit=11, force=True)

    assert captured == {"mode": "new", "limit": 11, "force": True}
    assert result["mode"] == "new"


def test_sync_thumbnails_rejects_invalid_mode():
    try:
        sync_thumbnails.body(None, mode="bogus")
    except ValueError as exc:
        assert "mode must be one of" in str(exc)
    else:
        raise AssertionError("Expected invalid mode to raise ValueError")


def test_sync_thumbnails_failed_uses_failed_mode_with_retry_policy(monkeypatch):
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
        return {"mode": mode, "synced_count": 0, "failed_count": 0, "skipped_count": 0, "results": []}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.youtube._execute_sync_youtube_thumbnails",
        fake_execute,
    )

    sync_thumbnails_failed.body(None, retry_after_days=6, max_retries=2, force=True)

    assert captured == {
        "mode": "failed",
        "limit": 50,
        "retry_after_days": 6,
        "max_retries": 2,
        "force": True,
    }
