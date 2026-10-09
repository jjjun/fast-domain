from fast_domain.arq.worker_registry import WorkerRegistry
from fast_domain.assets.arq.arq_defs import register_arq
from fast_domain.assets.tasks.assets import purge, verify, verify_failed
from fast_domain.assets.tasks.assets.link import (
    check_sites,
    check_sites_failed,
    sync_screenshots,
    sync_screenshots_failed,
)
from fast_domain.assets.tasks.assets.youtube import (
    download,
    download_failed,
    sync_thumbnails,
    sync_thumbnails_failed,
)
from fast_domain.config import config


def test_assets_arq_defs_register_verify_asset_job():
    registry = WorkerRegistry()

    register_arq(registry)

    assert [job.name for job in registry.jobs] == ["verify_asset_job"]
    assert registry.cron_jobs == []


def test_assets_maintenance_tasks_expose_arq_cron_metadata():
    assert purge.arq_cron == {"hour": 19, "minute": 15}
    assert verify.arq_cron == {"hour": 19, "minute": 0}
    assert verify_failed.arq_cron == {"hour": 19, "minute": 0}
    assert check_sites.arq_cron == {
        "hour": 19,
        "minute": 30,
        "timeout": config.assets.external_fetch_deadline_seconds * 50,
    }
    assert check_sites_failed.arq_cron == {
        "hour": 19,
        "minute": 45,
        "timeout": config.assets.external_fetch_deadline_seconds * 30,
    }
    assert sync_screenshots.arq_cron == {
        "hour": 20,
        "minute": 0,
        "timeout": config.assets.external_fetch_deadline_seconds * 50,
    }
    assert sync_screenshots_failed.arq_cron == {
        "hour": 20,
        "minute": 15,
        "timeout": config.assets.external_fetch_deadline_seconds * 30,
    }
    assert sync_thumbnails.arq_cron == {
        "hour": 20,
        "minute": 30,
        "timeout": config.assets.external_fetch_deadline_seconds * 100,
    }
    assert sync_thumbnails_failed.arq_cron == {
        "hour": 20,
        "minute": 45,
        "timeout": config.assets.external_fetch_deadline_seconds * 50,
    }
    assert download.arq_cron is None
    assert download_failed.arq_cron is None
