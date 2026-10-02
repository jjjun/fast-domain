from fast_domain.assets.tasks.assets.youtube import (
    delete_downloads,
    download,
)


def test_download_uses_new_mode_by_default(monkeypatch):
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
        captured.update({"mode": mode, "asset_ids": asset_ids, "limit": limit, "force": force})
        return {
            "mode": mode,
            "downloaded_count": 0,
            "failed_count": 0,
            "skipped_count": 0,
            "results": [],
        }

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.youtube._execute_download_youtube_assets",
        fake_execute,
    )

    result = download.body(None)

    assert captured == {"mode": "new", "asset_ids": None, "limit": 10, "force": False}
    assert result["mode"] == "new"








def test_delete_downloads_requires_asset_ids():
    try:
        delete_downloads.body(None)
    except ValueError as exc:
        assert "asset_ids is required" in str(exc)
    else:
        raise AssertionError("Expected missing asset_ids to raise ValueError")


def test_delete_downloads_passes_asset_ids(monkeypatch):
    captured = {}

    def fake_execute(*, asset_ids):
        captured["asset_ids"] = asset_ids
        return {
            "mode": "asset_ids",
            "deleted_count": 0,
            "failed_count": 0,
            "skipped_count": 0,
            "results": [],
        }

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.youtube._execute_delete_youtube_downloads",
        fake_execute,
    )

    result = delete_downloads.body(None, asset_ids="1,2")

    assert captured == {"asset_ids": [1, 2]}
    assert result["mode"] == "asset_ids"
