import importlib


def test_arq_worker_cron_jobs_follow_worker_launch_flag(monkeypatch):
    import fast_domain.arq.worker as arq_worker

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
