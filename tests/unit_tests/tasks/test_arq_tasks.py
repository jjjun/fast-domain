from fast_domain.arq.tasks.tasks import worker_start, worker_start_no_cron
from fast_domain.config import config


class DummyContext:
    def __init__(self):
        self.calls = []

    def run(self, command, pty=False, env=None):
        self.calls.append({"command": command, "pty": pty, "env": env or {}})


def test_worker_start_uses_configured_worker_module():
    ctx = DummyContext()
    original_module = config.arq.worker_module
    config.arq.worker_module = "pkg.worker.WorkerSettings"
    try:
        worker_start.body(ctx)
    finally:
        config.arq.worker_module = original_module

    assert ctx.calls[0]["command"] == "poetry run arq pkg.worker.WorkerSettings"
    assert ctx.calls[0]["env"] == {"FAST_DOMAIN_ARQ_CRON_ENABLED": "1"}


def test_worker_start_with_overrides_sets_env():
    ctx = DummyContext()
    worker_start.body(
        ctx,
        worker_module="custom.worker.WorkerSettings",
        cron_enabled="true",
    )

    assert ctx.calls[0]["command"] == "poetry run arq custom.worker.WorkerSettings"
    assert ctx.calls[0]["env"] == {
        "FAST_DOMAIN_ARQ_CRON_ENABLED": "1",
        "FAST_DOMAIN_ARQ_WORKER_MODULE": "custom.worker.WorkerSettings",
    }


def test_worker_start_no_cron_helper():
    ctx_false = DummyContext()
    worker_start_no_cron.body(ctx_false, worker_module="x.y.WorkerSettings")
    assert ctx_false.calls[0]["env"]["FAST_DOMAIN_ARQ_CRON_ENABLED"] == "0"
