from fast_domain.assets.tasks.arq_defs import (
    verify_asset_job,
    verify_failed_assets_job,
    verify_stale_assets_job,
)
from fast_domain.arq.worker_builder import build_worker_settings
from fast_domain.config import config


def test_worker_settings_functions_include_verification_jobs():
    worker_settings = build_worker_settings(["fast_domain.assets.tasks.arq_defs"])

    function_names = [function.name for function in worker_settings.functions]
    assert function_names == [
        "verify_asset_job",
        "verify_failed_assets_job",
        "verify_stale_assets_job",
    ]


def test_build_cron_jobs_disabled_returns_empty():
    original = config.arq.cron_enabled
    config.arq.cron_enabled = False
    try:
        assert build_worker_settings(["fast_domain.assets.tasks.arq_defs"]).cron_jobs == []
    finally:
        config.arq.cron_enabled = original


def test_build_cron_jobs_enabled_returns_two_jobs():
    original = config.arq.cron_enabled
    config.arq.cron_enabled = True
    try:
        jobs = build_worker_settings(["fast_domain.assets.tasks.arq_defs"]).cron_jobs
        assert len(jobs) == 2
    finally:
        config.arq.cron_enabled = original


def test_arq_defs_functions_keep_expected_names():
    assert verify_asset_job.__name__ == "verify_asset_job"
    assert verify_failed_assets_job.__name__ == "verify_failed_assets_job"
    assert verify_stale_assets_job.__name__ == "verify_stale_assets_job"
