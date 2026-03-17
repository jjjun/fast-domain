from fast_domain.assets.tasks.arq_worker import (
    WorkerSettings,
    _build_cron_jobs,
    verify_asset_job,
    verify_failed_assets_job,
    verify_stale_assets_job,
)
from fast_domain.config import config


def test_worker_settings_functions_include_verification_jobs():
    assert WorkerSettings.functions == [
        verify_asset_job,
        verify_failed_assets_job,
        verify_stale_assets_job,
    ]


def test_build_cron_jobs_disabled_returns_empty():
    original = config.arq.cron_enabled
    config.arq.cron_enabled = False
    try:
        assert _build_cron_jobs() == []
    finally:
        config.arq.cron_enabled = original


def test_build_cron_jobs_enabled_returns_two_jobs():
    original = config.arq.cron_enabled
    config.arq.cron_enabled = True
    try:
        jobs = _build_cron_jobs()
        assert len(jobs) == 2
    finally:
        config.arq.cron_enabled = original
