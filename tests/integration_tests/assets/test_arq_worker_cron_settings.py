import importlib


def test_arq_worker_cron_jobs_follow_config_toggle():
    from fast_domain.config import config
    import fast_domain.assets.tasks.arq_worker as arq_worker

    original = config.arq.cron_enabled

    try:
        config.arq.cron_enabled = False
        reloaded = importlib.reload(arq_worker)
        assert reloaded.WorkerSettings.cron_jobs == []

        config.arq.cron_enabled = True
        reloaded = importlib.reload(arq_worker)
        assert len(reloaded.WorkerSettings.cron_jobs) == 2
    finally:
        config.arq.cron_enabled = original
        importlib.reload(arq_worker)
