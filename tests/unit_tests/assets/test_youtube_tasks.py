from fast_domain.assets.tasks.assets.youtube import sync_thumbnails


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
