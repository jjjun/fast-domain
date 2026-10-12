import datetime
import sys
import types
from unittest.mock import Mock

import pytest
from repom.config import config as repom_config

from fast_domain.arq.worker_builder import (
    _build_cron_jobs,
    _worker_launch_cron_enabled,
    _worker_poll_delay_override,
    build_registry,
    build_worker_settings,
)
from fast_domain.arq.worker_definitions import CronDefinition
from fast_domain.config import config
from fast_domain.discovery import DiscoveryStrictError
from fast_domain.invoke import task


def test_build_registry_loads_assets_arq_defs():
    registry = build_registry(
        ["fast_domain.assets.arq.arq_defs"],
        ["fast_domain.assets.tasks"],
    )

    assert [job.name for job in registry.jobs] == [
        "verify_asset_job",
        "invoke_task:assets.purge",
        "invoke_task:assets.restore",
        "invoke_task:assets.verify",
        "invoke_task:assets.link.check-sites",
        "invoke_task:assets.link.sync-screenshots",
        "invoke_task:assets.youtube.delete-downloads",
        "invoke_task:assets.youtube.download",
        "invoke_task:assets.youtube.sync-thumbnails",
    ]
    assert [job.name for job in registry.cron_jobs] == [
        "assets.purge",
        "assets.verify",
        "assets.verify-failed",
        "assets.link.check-sites",
        "assets.link.check-sites-failed",
        "assets.link.sync-screenshots",
        "assets.link.sync-screenshots-failed",
        "assets.youtube.sync-thumbnails",
        "assets.youtube.sync-thumbnails-failed",
    ]


def test_build_registry_aggregates_strict_cron_and_random_failures(monkeypatch):
    @task
    def invalid_cron(c, mode="incremental"):
        pass

    @task
    def invalid_random(c, mode="incremental"):
        pass

    invalid_cron.arq_cron = {"minute": 0, "parameters": {"unknown": "value"}}
    invalid_random.arq_random = {
        "runs": 1,
        "window": "1d",
        "parameters": {"unknown": "value"},
    }

    monkeypatch.setattr(config, "discovery_strict", True)
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder._ensure_models_loaded_for_arq_worker",
        lambda: [],
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.resolve_invoke_tasks",
        lambda **_kwargs: [
            ("ops.invalid-cron", invalid_cron),
            ("ops.invalid-random", invalid_random),
        ],
    )

    with pytest.raises(DiscoveryStrictError) as exc_info:
        build_registry(module_names=[], task_package_names=[])

    assert len(exc_info.value.failures) == 2
    messages = [failure.message for failure in exc_info.value.failures]
    assert any("arq_cron" in message and "ops.invalid-cron" in message for message in messages)
    assert any(
        "arq_random" in message and "ops.invalid-random" in message
        for message in messages
    )


async def sample_cron_job(ctx):
    return None


def _sample_cron_definitions() -> list[CronDefinition]:
    return [
        CronDefinition(
            func=sample_cron_job,
            name="sample.cron",
            hour=3,
            minute=15,
        )
    ]


@pytest.mark.parametrize(
    ("environment_value", "expected_value", "raises"),
    [
        pytest.param(None, True, False, id="unset-defaults-enabled"),
        pytest.param("1", True, False, id="enabled"),
        pytest.param("0", False, False, id="disabled"),
        pytest.param("sometimes", None, True, id="invalid-value"),
    ],
)
def test_worker_launch_cron_enabled_from_environment(
    monkeypatch,
    environment_value,
    expected_value,
    raises,
):
    if environment_value is None:
        monkeypatch.delenv("FAST_DOMAIN_ARQ_CRON_ENABLED", raising=False)
    else:
        monkeypatch.setenv("FAST_DOMAIN_ARQ_CRON_ENABLED", environment_value)

    if raises:
        with pytest.raises(
            ValueError,
            match="FAST_DOMAIN_ARQ_CRON_ENABLED must be a boolean value",
        ):
            _worker_launch_cron_enabled()
    else:
        assert _worker_launch_cron_enabled() is expected_value


@pytest.mark.parametrize(
    ("environment_value", "expected_value", "raises"),
    [
        pytest.param(None, None, False, id="unset-defaults-none"),
        pytest.param("2.0", 2.0, False, id="valid-float"),
        pytest.param("soon", None, True, id="invalid-float"),
    ],
)
def test_worker_poll_delay_override_from_environment(
    monkeypatch,
    environment_value,
    expected_value,
    raises,
):
    if environment_value is None:
        monkeypatch.delenv("FAST_DOMAIN_ARQ_POLL_DELAY_SECONDS", raising=False)
    else:
        monkeypatch.setenv("FAST_DOMAIN_ARQ_POLL_DELAY_SECONDS", environment_value)

    if raises:
        with pytest.raises(
            ValueError,
            match="FAST_DOMAIN_ARQ_POLL_DELAY_SECONDS must be a float",
        ):
            _worker_poll_delay_override()
    else:
        assert _worker_poll_delay_override() == expected_value


def test_build_worker_settings_omits_poll_delay_when_env_unset(monkeypatch):
    monkeypatch.delenv("FAST_DOMAIN_ARQ_POLL_DELAY_SECONDS", raising=False)

    worker_settings = build_worker_settings([], [])

    assert not hasattr(worker_settings, "poll_delay")


def test_build_worker_settings_uses_utc_timezone():
    worker_settings = build_worker_settings([], [])

    assert worker_settings.timezone == datetime.timezone.utc


def test_build_worker_settings_uses_configured_poll_delay(monkeypatch):
    monkeypatch.setenv("FAST_DOMAIN_ARQ_POLL_DELAY_SECONDS", "2.0")

    worker_settings = build_worker_settings([], [])

    assert worker_settings.poll_delay == 2.0


def test_build_cron_jobs_uses_explicit_enabled_flag():
    cron_jobs = _build_cron_jobs(_sample_cron_definitions(), cron_enabled=True)

    assert [job.name for job in cron_jobs] == ["sample.cron"]


def test_build_cron_jobs_uses_explicit_disabled_flag():
    assert _build_cron_jobs(_sample_cron_definitions(), cron_enabled=False) == []


def test_build_worker_settings_cron_enabled_returns_expected_jobs(monkeypatch):
    monkeypatch.delenv("FAST_DOMAIN_ARQ_CRON_ENABLED", raising=False)

    worker_settings = build_worker_settings(
        ["fast_domain.assets.arq.arq_defs"],
        ["fast_domain.assets.tasks"],
    )

    assert len(worker_settings.cron_jobs) == 9
    assert [function.name for function in worker_settings.functions] == [
        "verify_asset_job",
        "invoke_task:assets.purge",
        "invoke_task:assets.restore",
        "invoke_task:assets.verify",
        "invoke_task:assets.link.check-sites",
        "invoke_task:assets.link.sync-screenshots",
        "invoke_task:assets.youtube.delete-downloads",
        "invoke_task:assets.youtube.download",
        "invoke_task:assets.youtube.sync-thumbnails",
        "assets.purge",
        "assets.verify",
        "assets.verify-failed",
        "assets.link.check-sites",
        "assets.link.check-sites-failed",
        "assets.link.sync-screenshots",
        "assets.link.sync-screenshots-failed",
        "assets.youtube.sync-thumbnails",
        "assets.youtube.sync-thumbnails-failed",
    ]


def test_build_worker_settings_no_cron_excludes_scheduled_functions(monkeypatch):
    monkeypatch.setenv("FAST_DOMAIN_ARQ_CRON_ENABLED", "0")

    @task(arq_cron={"minute": 0})
    def cron_only(c):
        pass

    @task(arq_random={"runs": 2, "window": "1d"})
    def random_only(c):
        pass

    @task(api_enabled=True)
    def api_only(c):
        pass

    @task(api_enabled=True, arq_random={"runs": 1, "window": "1d"})
    def api_random(c):
        pass

    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.resolve_invoke_tasks",
        lambda package_names: [
            ("ops.cron-only", cron_only),
            ("ops.random-only", random_only),
            ("ops.api-only", api_only),
            ("ops.api-random", api_random),
        ],
    )

    worker_settings = build_worker_settings([], ["project.tasks"])

    assert worker_settings.cron_jobs == []
    assert [function.name for function in worker_settings.functions] == [
        "invoke_task:ops.api-only",
        "invoke_task:ops.api-random",
    ]


def test_build_worker_settings_cron_enabled_keeps_scheduled_functions(monkeypatch):
    monkeypatch.setenv("FAST_DOMAIN_ARQ_CRON_ENABLED", "1")

    @task(arq_cron={"minute": 0})
    def cron_only(c):
        pass

    @task(arq_random={"runs": 2, "window": "1d"})
    def random_only(c):
        pass

    @task(api_enabled=True)
    def api_only(c):
        pass

    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.resolve_invoke_tasks",
        lambda package_names: [
            ("ops.cron-only", cron_only),
            ("ops.random-only", random_only),
            ("ops.api-only", api_only),
        ],
    )

    worker_settings = build_worker_settings([], ["project.tasks"])

    assert [cron_job.name for cron_job in worker_settings.cron_jobs] == [
        "ops.cron-only",
        "invoke_random_planner:ops.random-only",
    ]
    assert [function.name for function in worker_settings.functions] == [
        "invoke_random_task:ops.random-only",
        "invoke_task:ops.api-only",
        "ops.cron-only",
        "invoke_random_planner:ops.random-only",
    ]


def test_build_worker_settings_skips_invalid_scheduled_parameters(monkeypatch, caplog):
    @task(arq_cron={"minute": 0, "parameters": {"mode": 1}})
    def invalid_cron(c, mode="incremental"):
        pass

    @task(arq_cron={"minute": 15})
    def valid_cron(c):
        pass

    @task(arq_random={"runs": 1, "window": "1d", "parameters": {"mode": 1}})
    def invalid_random(c, mode="incremental"):
        pass

    @task(arq_random={"runs": 1, "window": "1d"})
    def valid_random(c):
        pass

    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.resolve_invoke_tasks",
        lambda package_names: [
            ("ops.invalid-cron", invalid_cron),
            ("ops.valid-cron", valid_cron),
            ("ops.invalid-random", invalid_random),
            ("ops.valid-random", valid_random),
        ],
    )

    worker_settings = build_worker_settings([], ["project.tasks"])

    assert [cron_job.name for cron_job in worker_settings.cron_jobs] == [
        "ops.valid-cron",
        "invoke_random_planner:ops.valid-random",
    ]
    assert [function.name for function in worker_settings.functions] == [
        "invoke_random_task:ops.valid-random",
        "ops.valid-cron",
        "invoke_random_planner:ops.valid-random",
    ]
    assert "Skipping arq_cron registration for task ops.invalid-cron" in caplog.text
    assert "Skipping arq_random registration for task ops.invalid-random" in caplog.text


def test_build_worker_settings_preserves_unauthenticated_redis(monkeypatch):
    monkeypatch.setattr(repom_config.redis, "password", None)

    worker_settings = build_worker_settings([], [])

    assert worker_settings.redis_settings.password is None


async def test_build_worker_settings_installs_and_stops_errorlog(monkeypatch):
    from fast_domain.config import config

    logging_capture = Mock()
    monkeypatch.setattr(config.errorlog, "enable", True)
    monkeypatch.setattr(
        "fast_domain.errorlog.capture.install_errorlog_logging",
        Mock(return_value=logging_capture),
    )

    worker_settings = build_worker_settings([], [])
    ctx = {}

    await worker_settings.on_startup(ctx)
    await worker_settings.on_shutdown(ctx)

    assert ctx == {}
    logging_capture.stop.assert_called_once()


def test_build_worker_settings_omits_errorlog_hooks_when_disabled(monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.errorlog, "enable", False)

    worker_settings = build_worker_settings([], [])

    assert worker_settings.on_startup is None
    assert worker_settings.on_shutdown is None


def test_build_worker_settings_passes_configured_redis_password(monkeypatch):
    monkeypatch.setattr(repom_config.redis, "password", "redis-secret")

    worker_settings = build_worker_settings([], [])

    assert worker_settings.redis_settings.password == "redis-secret"


def test_build_registry_loads_models_before_importing_arq_defs(monkeypatch):
    load_models = Mock()
    fake_utility = types.SimpleNamespace(load_models=load_models)
    monkeypatch.setitem(sys.modules, "repom.utility", fake_utility)

    import_calls: list[str] = []

    def fake_import_module(module_name: str):
        import_calls.append(module_name)
        module = types.SimpleNamespace(register_arq=lambda registry: None, __name__=module_name)
        return module

    monkeypatch.setattr("fast_domain.arq.worker_builder.importlib.import_module", fake_import_module)

    build_registry(["tests.fixtures.fake.tasks.arq_defs"], [])

    load_models.assert_called_once_with(context="arq_worker")
    assert import_calls == ["tests.fixtures.fake.tasks.arq_defs"]


def test_build_registry_skips_model_loading_when_repom_missing(monkeypatch):
    monkeypatch.delitem(sys.modules, "repom.utility", raising=False)

    real_import = __import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "repom.utility":
            raise ImportError("repom missing")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr("builtins.__import__", fake_import)
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.importlib.import_module",
        lambda module_name: types.SimpleNamespace(register_arq=lambda registry: None, __name__=module_name),
    )

    registry = build_registry(["tests.fixtures.fake.tasks.arq_defs"], [])

    assert registry.jobs == []
    assert registry.cron_jobs == []


def test_build_registry_auto_registers_invoke_task_crons_from_task_packages(monkeypatch):
    register_crons = Mock()
    register_jobs = Mock()
    register_random = Mock()
    resolved_tasks = [("project.cleanup", object())]
    resolve_tasks = Mock(return_value=resolved_tasks)

    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.register_invoke_task_crons",
        register_crons,
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.register_invoke_task_jobs",
        register_jobs,
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.register_invoke_task_random",
        register_random,
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.load_arq_definition_modules",
        lambda module_names: [],
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.resolve_invoke_tasks",
        resolve_tasks,
    )

    build_registry(["tests.fixtures.fake.tasks.arq_defs"], ["project.tasks"])

    resolve_tasks.assert_called_once_with(package_names=["project.tasks"])
    register_crons.assert_called_once()
    assert register_crons.call_args.kwargs["tasks"] == resolved_tasks
    register_random.assert_called_once()
    assert register_random.call_args.kwargs["tasks"] == resolved_tasks
    register_jobs.assert_called_once()
    assert register_jobs.call_args.kwargs["tasks"] == resolved_tasks


def test_build_registry_does_not_register_stale_task_reconciliation_when_disabled(
    monkeypatch,
):
    original_enabled = config.tasks.enable_stale_task_reconciliation
    config.tasks.enable_stale_task_reconciliation = False

    try:
        monkeypatch.setattr(
            "fast_domain.arq.worker_builder.load_arq_definition_modules",
            lambda module_names: [],
        )

        registry = build_registry([], ["fast_domain.invoke.tasks"])

        assert "tasks.reconcile-stale-task-logs" not in {
            cron_job.name for cron_job in registry.cron_jobs
        }
    finally:
        config.tasks.enable_stale_task_reconciliation = original_enabled


def test_build_registry_uses_arq_task_packages_by_default(monkeypatch):
    register_crons = Mock()
    register_jobs = Mock()
    register_random = Mock()
    resolved_tasks = [("project.cleanup", object())]
    resolve_tasks = Mock(return_value=resolved_tasks)

    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.register_invoke_task_crons",
        register_crons,
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.register_invoke_task_jobs",
        register_jobs,
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.register_invoke_task_random",
        register_random,
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.load_arq_definition_modules",
        lambda module_names: [],
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.fast_domain_config.get_arq_definition_packages",
        lambda: [],
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.fast_domain_config.get_arq_task_packages",
        lambda: ["project.tasks"],
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.resolve_invoke_tasks",
        resolve_tasks,
    )

    build_registry()

    resolve_tasks.assert_called_once_with(package_names=["project.tasks"])
    register_crons.assert_called_once()
    assert register_crons.call_args.kwargs["tasks"] == resolved_tasks
    register_random.assert_called_once()
    assert register_random.call_args.kwargs["tasks"] == resolved_tasks
    register_jobs.assert_called_once()
    assert register_jobs.call_args.kwargs["tasks"] == resolved_tasks


def test_build_registry_with_explicit_module_names_disables_default_task_package_resolution(
    monkeypatch,
):
    register_crons = Mock()
    register_jobs = Mock()
    register_random = Mock()
    resolve_tasks = Mock(return_value=[])

    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.register_invoke_task_crons",
        register_crons,
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.register_invoke_task_jobs",
        register_jobs,
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.register_invoke_task_random",
        register_random,
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.load_arq_definition_modules",
        lambda module_names: [],
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.fast_domain_config.get_arq_task_packages",
        lambda: ["project.tasks"],
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.resolve_invoke_tasks",
        resolve_tasks,
    )

    build_registry(["project.arq.arq_defs"])

    resolve_tasks.assert_called_once_with(package_names=[])
    register_crons.assert_called_once()
    assert register_crons.call_args.kwargs["tasks"] == []
    register_random.assert_called_once()
    assert register_random.call_args.kwargs["tasks"] == []
    register_jobs.assert_called_once()
    assert register_jobs.call_args.kwargs["tasks"] == []


def test_build_registry_resolves_invoke_tasks_once_for_crons_and_jobs(monkeypatch):
    register_crons = Mock()
    register_jobs = Mock()
    register_random = Mock()
    resolved_tasks = [("project.cleanup", object())]
    resolve_tasks = Mock(return_value=resolved_tasks)

    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.register_invoke_task_crons",
        register_crons,
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.register_invoke_task_jobs",
        register_jobs,
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.register_invoke_task_random",
        register_random,
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.load_arq_definition_modules",
        lambda module_names: [],
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.fast_domain_config.get_arq_definition_packages",
        lambda: [],
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.fast_domain_config.get_arq_task_packages",
        lambda: ["project.tasks"],
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.resolve_invoke_tasks",
        resolve_tasks,
    )

    build_registry()

    resolve_tasks.assert_called_once_with(package_names=["project.tasks"])
    assert register_crons.call_args.kwargs["tasks"] is resolved_tasks
    assert register_random.call_args.kwargs["tasks"] is resolved_tasks
    assert register_jobs.call_args.kwargs["tasks"] is resolved_tasks


def test_build_registry_discovers_invoke_tasks_once(monkeypatch):
    list_tasks = Mock(return_value=[("project.regular", object())])

    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.load_arq_definition_modules",
        lambda module_names: [],
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.fast_domain_config.get_arq_definition_packages",
        lambda: [],
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder.fast_domain_config.get_arq_task_packages",
        lambda: ["project.tasks"],
    )
    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.list_tasks_from_packages",
        list_tasks,
    )

    build_registry()

    list_tasks.assert_called_once_with(["project.tasks"])
