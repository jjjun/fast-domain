from fast_domain.arq.worker_builder import build_registry, build_worker_settings
from fast_domain.config import config


def test_build_registry_loads_assets_arq_defs():
    registry = build_registry(["fast_domain.assets.tasks.arq_defs"])

    assert [job.name for job in registry.jobs] == [
        "verify_asset_job",
        "verify_failed_assets_job",
        "verify_stale_assets_job",
    ]
    assert [job.name for job in registry.cron_jobs] == [
        "verify_failed_assets_job",
        "verify_stale_assets_job",
    ]


def test_build_worker_settings_cron_disabled_returns_no_cron_jobs():
    original = config.arq.cron_enabled
    config.arq.cron_enabled = False
    try:
        worker_settings = build_worker_settings(["fast_domain.assets.tasks.arq_defs"])
        assert worker_settings.cron_jobs == []
    finally:
        config.arq.cron_enabled = original


def test_build_worker_settings_cron_enabled_returns_expected_jobs():
    original = config.arq.cron_enabled
    config.arq.cron_enabled = True
    try:
        worker_settings = build_worker_settings(["fast_domain.assets.tasks.arq_defs"])
        assert len(worker_settings.cron_jobs) == 2
        assert [function.name for function in worker_settings.functions] == [
            "verify_asset_job",
            "verify_failed_assets_job",
            "verify_stale_assets_job",
        ]
    finally:
        config.arq.cron_enabled = original
