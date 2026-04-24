from fast_domain.assets.arq.arq_defs import register_arq, verify_asset_job
from fast_domain.assets.tasks.assets import purge, verify, verify_failed
from fast_domain.assets.tasks.assets.link import check_failed_sites, check_sites, sync_failed_screenshots, sync_screenshots
from fast_domain.assets.tasks.assets.youtube import sync_failed_thumbnails, sync_thumbnails
from fast_domain.arq.worker_registry import WorkerRegistry


def test_assets_arq_defs_register_verify_asset_job():
    registry = WorkerRegistry()

    register_arq(registry)

    assert [job.name for job in registry.jobs] == ["verify_asset_job"]
    assert registry.cron_jobs == []


def test_arq_defs_functions_keep_expected_names():
    assert verify_asset_job.__name__ == "verify_asset_job"


def test_assets_maintenance_tasks_expose_arq_cron_metadata():
    assert purge.arq_cron == {"hour": 12, "minute": 4}
    assert verify.arq_cron == {"hour": 3, "minute": 30}
    assert verify_failed.arq_cron == {"hour": {0, 6, 12, 18}, "minute": 0}
    assert check_sites.arq_cron == {"hour": 3, "minute": 0}
    assert check_failed_sites.arq_cron == {"hour": 3, "minute": 30}
    assert sync_screenshots.arq_cron == {"hour": 5, "minute": 0}
    assert sync_failed_screenshots.arq_cron == {"hour": 5, "minute": 30}
    assert sync_thumbnails.arq_cron == {"hour": 4, "minute": 0}
    assert sync_failed_thumbnails.arq_cron == {"hour": 4, "minute": 30}
