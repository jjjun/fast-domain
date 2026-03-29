from fast_domain.assets.tasks.arq_defs import (
    verify_asset_job,
)
from fast_domain.assets.tasks.assets import verify_failed_assets, verify_stale_assets
from fast_domain.arq.worker_builder import build_worker_settings
from fast_domain.config import config


def test_worker_settings_functions_include_verification_jobs():
    worker_settings = build_worker_settings(
        ["fast_domain.assets.tasks.arq_defs"],
        ["fast_domain.assets.tasks"],
    )

    function_names = [function.name for function in worker_settings.functions]
    assert function_names == [
        "verify_asset_job",
        "assets.verify-failed-assets",
        "assets.verify-stale-assets",
    ]


def test_build_cron_jobs_disabled_returns_empty():
    original = config.arq.cron_enabled
    config.arq.cron_enabled = False
    try:
        assert build_worker_settings(
            ["fast_domain.assets.tasks.arq_defs"],
            ["fast_domain.assets.tasks"],
        ).cron_jobs == []
    finally:
        config.arq.cron_enabled = original


def test_build_cron_jobs_enabled_returns_two_jobs():
    original = config.arq.cron_enabled
    config.arq.cron_enabled = True
    try:
        jobs = build_worker_settings(
            ["fast_domain.assets.tasks.arq_defs"],
            ["fast_domain.assets.tasks"],
        ).cron_jobs
        assert len(jobs) == 2
    finally:
        config.arq.cron_enabled = original


def test_arq_defs_functions_keep_expected_names():
    assert verify_asset_job.__name__ == "verify_asset_job"


def test_assets_maintenance_tasks_expose_arq_cron_metadata():
    assert verify_failed_assets.arq_cron == {"minute": 0}
    assert verify_stale_assets.arq_cron == {"hour": 3, "minute": 30}
