import sys
import types
from unittest.mock import Mock

from repom.config import config as repom_config

from fast_domain.arq.config import ArqConfig
from fast_domain.arq.worker_builder import build_registry, build_worker_settings
from fast_domain.config import config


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


def test_arq_config_defaults_cron_enabled():
    assert ArqConfig().cron_enabled is True


def test_build_worker_settings_cron_disabled_returns_no_cron_jobs():
    original = config.arq.cron_enabled
    config.arq.cron_enabled = False
    try:
        worker_settings = build_worker_settings(
            ["fast_domain.assets.arq.arq_defs"],
            ["fast_domain.assets.tasks"],
        )
        assert worker_settings.cron_jobs == []
    finally:
        config.arq.cron_enabled = original


def test_build_worker_settings_cron_enabled_returns_expected_jobs():
    original = config.arq.cron_enabled
    config.arq.cron_enabled = True
    try:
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
    finally:
        config.arq.cron_enabled = original


def test_build_worker_settings_preserves_unauthenticated_redis(monkeypatch):
    monkeypatch.setattr(repom_config.redis, "password", None)

    worker_settings = build_worker_settings([], [])

    assert worker_settings.redis_settings.password is None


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
