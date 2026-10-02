import pytest

from fast_domain.assets.tasks.assets import link, verification, youtube
from tests.unit_tests.assets._task_wiring import assert_task_call, invoke_task


@pytest.mark.parametrize(
    ("task", "patch_target", "body_kwargs", "expected_kwargs"),
    [
        pytest.param(
            verification.verify_failed,
            "fast_domain.assets.tasks.assets.verification._execute_verify_assets",
            {"retry_after_days": 5, "max_retries": 2, "force": True},
            {
                "limit": 50,
                "mode": "failed",
                "source": "arq-cron",
                "retry_after_days": 5,
                "max_retries": 2,
                "force": True,
            },
            id="asset-verification-failed-mode",
        ),
        pytest.param(
            link.check_sites_failed,
            "fast_domain.assets.tasks.assets.link._execute_check_link_sites",
            {"retry_after_days": 3, "max_retries": 2, "force": True},
            {
                "mode": "failed",
                "limit": 30,
                "retry_after_days": 3,
                "max_retries": 2,
                "force": True,
            },
            id="link-site-failed-mode",
        ),
        pytest.param(
            link.sync_screenshots_failed,
            "fast_domain.assets.tasks.assets.link._execute_sync_link_screenshots",
            {"retry_after_days": 4, "max_retries": 1, "force": True},
            {
                "mode": "failed",
                "limit": 30,
                "retry_after_days": 4,
                "max_retries": 1,
                "force": True,
            },
            id="link-screenshot-failed-mode",
        ),
        pytest.param(
            youtube.sync_thumbnails_failed,
            "fast_domain.assets.tasks.assets.youtube._execute_sync_youtube_thumbnails",
            {"retry_after_days": 6, "max_retries": 2, "force": True},
            {
                "mode": "failed",
                "limit": 50,
                "retry_after_days": 6,
                "max_retries": 2,
                "force": True,
            },
            id="youtube-thumbnail-failed-mode",
        ),
        pytest.param(
            youtube.download_failed,
            "fast_domain.assets.tasks.assets.youtube._execute_download_youtube_assets",
            {"retry_after_days": 5, "max_retries": 2, "force": True},
            {
                "mode": "failed",
                "limit": 10,
                "retry_after_days": 5,
                "max_retries": 2,
                "force": True,
            },
            id="youtube-download-failed-mode",
        ),
    ],
)
def test_failed_mode_tasks_apply_family_retry_policy(
    monkeypatch,
    task,
    patch_target,
    body_kwargs,
    expected_kwargs,
):
    assert_task_call(
        monkeypatch,
        task=task,
        patch_target=patch_target,
        body_kwargs=body_kwargs,
        expected_kwargs=expected_kwargs,
    )


@pytest.mark.parametrize(
    ("task", "patch_target", "body_kwargs", "expected_kwargs"),
    [
        pytest.param(
            verification.verify,
            "fast_domain.assets.tasks.assets.verification._execute_verify_assets_balanced",
            {},
            {"limit": 100, "source": "manual"},
            id="asset-verification-balanced-default-limit",
        ),
        pytest.param(
            verification.verify,
            "fast_domain.assets.tasks.assets.verification._execute_verify_assets_balanced",
            {"limit": 50},
            {"limit": 50, "source": "manual"},
            id="asset-verification-balanced-explicit-limit",
        ),
        pytest.param(
            link.check_sites,
            "fast_domain.assets.tasks.assets.link._execute_check_link_sites_balanced",
            {},
            {"limit": 50, "force": False},
            id="link-site-balanced-default-limit",
        ),
        pytest.param(
            link.sync_screenshots,
            "fast_domain.assets.tasks.assets.link._execute_sync_link_screenshots_balanced",
            {},
            {"limit": 50, "force": False},
            id="link-screenshot-balanced-default-limit",
        ),
        pytest.param(
            youtube.sync_thumbnails,
            "fast_domain.assets.tasks.assets.youtube._execute_sync_youtube_thumbnails_balanced",
            {},
            {"limit": 100, "force": False},
            id="youtube-thumbnail-balanced-default-limit",
        ),
    ],
)
def test_balanced_tasks_apply_limits(
    monkeypatch,
    task,
    patch_target,
    body_kwargs,
    expected_kwargs,
):
    assert_task_call(
        monkeypatch,
        task=task,
        patch_target=patch_target,
        body_kwargs=body_kwargs,
        expected_kwargs=expected_kwargs,
    )


@pytest.mark.parametrize(
    ("task", "patch_target", "body_kwargs", "expected_kwargs"),
    [
        pytest.param(
            verification.verify,
            "fast_domain.assets.tasks.assets.verification._execute_verify_assets",
            {"mode": "stale", "limit": 25},
            {"limit": 25, "mode": "stale", "source": "manual"},
            id="asset-verification-explicit-mode",
        ),
        pytest.param(
            link.check_sites,
            "fast_domain.assets.tasks.assets.link._execute_check_link_sites",
            {"mode": "stale", "limit": 12, "force": True},
            {"mode": "stale", "limit": 12, "force": True},
            id="link-site-explicit-mode",
        ),
        pytest.param(
            link.sync_screenshots,
            "fast_domain.assets.tasks.assets.link._execute_sync_link_screenshots",
            {"mode": "all", "limit": 9, "force": True},
            {"mode": "all", "limit": 9, "force": True},
            id="link-screenshot-explicit-mode",
        ),
        pytest.param(
            youtube.sync_thumbnails,
            "fast_domain.assets.tasks.assets.youtube._execute_sync_youtube_thumbnails",
            {"mode": "new", "limit": 11, "force": True},
            {"mode": "new", "limit": 11, "force": True},
            id="youtube-thumbnail-explicit-mode",
        ),
    ],
)
def test_mode_tasks_forward_explicit_mode_and_limit(
    monkeypatch,
    task,
    patch_target,
    body_kwargs,
    expected_kwargs,
):
    assert_task_call(
        monkeypatch,
        task=task,
        patch_target=patch_target,
        body_kwargs=body_kwargs,
        expected_kwargs=expected_kwargs,
    )


@pytest.mark.parametrize(
    ("task", "patch_target", "body_kwargs", "expected_kwargs", "expected_args"),
    [
        pytest.param(
            verification.verify,
            "fast_domain.assets.tasks.assets.verification._execute_verify_assets",
            {"asset_ids": "3,4"},
            {"mode": "all", "source": "manual"},
            ([3, 4],),
            id="asset-verification-explicit-asset-ids",
        ),
        pytest.param(
            link.check_sites,
            "fast_domain.assets.tasks.assets.link._execute_check_link_sites",
            {"asset_ids": "7,8", "mode": "bogus", "force": True},
            {"asset_ids": [7, 8], "mode": "all", "force": True, "source": "api"},
            (),
            id="link-site-explicit-asset-ids",
        ),
        pytest.param(
            link.sync_screenshots,
            "fast_domain.assets.tasks.assets.link._execute_sync_link_screenshots",
            {"asset_ids": "7,8", "mode": "bogus", "force": True},
            {"asset_ids": [7, 8], "mode": "all", "force": True, "source": "api"},
            (),
            id="link-screenshot-explicit-asset-ids",
        ),
        pytest.param(
            youtube.sync_thumbnails,
            "fast_domain.assets.tasks.assets.youtube._execute_sync_youtube_thumbnails",
            {"asset_ids": "1,2", "mode": "bogus"},
            {"mode": "all", "asset_ids": [1, 2], "force": False, "source": "api"},
            (),
            id="youtube-thumbnail-explicit-asset-ids",
        ),
        pytest.param(
            youtube.download,
            "fast_domain.assets.tasks.assets.youtube._execute_download_youtube_assets",
            {"asset_ids": "1,2", "mode": "bogus", "force": True},
            {"mode": "all", "asset_ids": [1, 2], "force": True, "source": "api"},
            (),
            id="youtube-download-explicit-asset-ids",
        ),
    ],
)
def test_asset_id_tasks_parse_ids_and_bypass_modes(
    monkeypatch,
    task,
    patch_target,
    body_kwargs,
    expected_kwargs,
    expected_args,
):
    assert_task_call(
        monkeypatch,
        task=task,
        patch_target=patch_target,
        body_kwargs=body_kwargs,
        expected_kwargs=expected_kwargs,
        expected_args=expected_args,
    )


@pytest.mark.parametrize(
    ("task", "body_kwargs"),
    [
        pytest.param(verification.verify, {"mode": "bogus"}, id="asset-verification-invalid-mode"),
        pytest.param(link.check_sites, {"mode": "bogus"}, id="link-site-invalid-mode"),
        pytest.param(youtube.sync_thumbnails, {"mode": "bogus"}, id="youtube-thumbnail-invalid-mode"),
        pytest.param(youtube.download, {"mode": "stale"}, id="youtube-download-invalid-mode"),
    ],
)
def test_mode_tasks_reject_invalid_modes(task, body_kwargs):
    with pytest.raises(ValueError, match="mode must be one of"):
        invoke_task(task, body_kwargs)
