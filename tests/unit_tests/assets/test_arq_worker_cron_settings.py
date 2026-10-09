import importlib

from fast_domain.config import config


def test_external_fetch_maintenance_crons_cover_their_default_batches():
    from fast_domain.assets.tasks.assets.link import (
        check_sites,
        check_sites_failed,
        sync_screenshots,
        sync_screenshots_failed,
    )
    from fast_domain.assets.tasks.assets.youtube import (
        sync_thumbnails,
        sync_thumbnails_failed,
    )

    expected_limits = {
        check_sites: 50,
        sync_screenshots: 50,
        check_sites_failed: 30,
        sync_screenshots_failed: 30,
        sync_thumbnails: 100,
        sync_thumbnails_failed: 50,
    }

    for task, batch_limit in expected_limits.items():
        assert task.arq_cron["timeout"] >= (
            config.assets.external_fetch_deadline_seconds * batch_limit
        )


def test_arq_worker_cron_jobs_follow_worker_launch_flag(monkeypatch):
    import fast_domain.arq.worker as arq_worker

    monkeypatch.setattr(config.assets, "enable", True)
    monkeypatch.setattr(config.arq, "enable", True)
    monkeypatch.setenv("FAST_DOMAIN_ARQ_CRON_ENABLED", "0")
    reloaded = importlib.reload(arq_worker)
    assert reloaded.WorkerSettings.cron_jobs == []
    function_names = {function.name for function in reloaded.WorkerSettings.functions}
    assert "assets.verify" not in function_names
    assert "assets.verify-failed" not in function_names
    assert "verify_asset_job" in function_names
    assert "invoke_task:assets.verify" in function_names

    monkeypatch.setenv("FAST_DOMAIN_ARQ_CRON_ENABLED", "1")
    reloaded = importlib.reload(arq_worker)
    cron_job_names = {job.name for job in reloaded.WorkerSettings.cron_jobs}
    assert "assets.verify" in cron_job_names
    assert "assets.verify-failed" in cron_job_names

    monkeypatch.delenv("FAST_DOMAIN_ARQ_CRON_ENABLED", raising=False)
    importlib.reload(arq_worker)
