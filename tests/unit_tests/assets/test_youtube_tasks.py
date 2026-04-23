from fast_domain.assets.tasks.assets.youtube import sync_thumbnails


def test_sync_thumbnails_uses_default_limit_for_mode_execution(monkeypatch):
    captured = {}

    def fake_execute_sync_youtube_thumbnails(*, mode="none", asset_ids=None, limit=None, force=False):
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
        "fast_domain.assets.tasks.assets.youtube._execute_sync_youtube_thumbnails",
        fake_execute_sync_youtube_thumbnails,
    )

    result = sync_thumbnails.body(None)

    assert captured == {
        "mode": "none",
        "asset_ids": None,
        "limit": 100,
        "force": False,
    }
    assert result == {"synced_count": 0}
