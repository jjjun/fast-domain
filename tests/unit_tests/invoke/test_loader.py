"""Unit tests for the invoke task loader."""

import sys
import types
from collections import OrderedDict

import pytest
from basekit.discovery import DiscoveryFailure
from invoke import Collection, Program

from fast_domain.discovery import DiscoveryStrictError
from fast_domain.invoke import loader, task
from fast_domain.invoke.loader import (
    _group_modules_by_task_package,
    list_tasks_from_config,
    list_tasks_from_packages,
    load_task_collection_from_config,
    load_tasks_from_config,
)
from fast_domain.invoke.registry import _collect_snapshot_from_collection


class TestLoadTasksFromConfig:
    """Coverage for package-based task loading."""

    @pytest.mark.parametrize("enable_tracking", [True, False])
    def test_load_tasks_returns_a_collection_with_config_attached(
        self, monkeypatch, enable_tracking
    ):
        """The result is a Collection carrying the config, never a Program."""
        from fast_domain.config import config

        monkeypatch.setattr(config.tasks, "task_packages", None)
        monkeypatch.setattr(config.tasks, "enable_tracking", enable_tracking)

        result = load_tasks_from_config()

        assert not isinstance(result, Program)
        assert type(result) is Collection
        assert result._fast_domain_config is config

    @pytest.mark.parametrize("enable_tracking", [True, False])
    def test_load_tasks_result_passes_through_program_unwrapping(
        self, monkeypatch, enable_tracking
    ):
        """A tasks.py that unwraps a Program still gets the same Collection."""
        from fast_domain.config import config

        monkeypatch.setattr(config.tasks, "task_packages", None)
        monkeypatch.setattr(config.tasks, "enable_tracking", enable_tracking)

        result = load_tasks_from_config()

        assert (result.namespace if isinstance(result, Program) else result) is result

    def test_load_tasks_from_config_without_task_packages(self, monkeypatch):
        """No enabled packages should produce an empty collection."""
        from fast_domain.config import config
        monkeypatch.setattr(config.tasks, "task_packages", None)
        monkeypatch.setattr(config.tasks, "enable", False)
        monkeypatch.setattr(config.auth, "enable", False)
        monkeypatch.setattr(config.arq, "enable", False)
        monkeypatch.setattr(config.assets, "enable", False)
        monkeypatch.setattr(config.info, "enable", False)
        collection = load_tasks_from_config()

        assert isinstance(collection, Collection)
        assert len(collection.collections) == 0

    def test_get_task_packages_auto_includes_assets_auth_arq_and_info_when_enabled(self):
        """hook_config should enable built-in assets/auth/arq/info task packages for fast-domain."""
        from fast_domain.config import FastDomainConfig
        from fast_domain.config_hook import hook_config

        cfg = FastDomainConfig()
        cfg = hook_config(cfg)

        packages = cfg.get_task_packages()

        assert cfg.assets.youtube_download_enabled is True
        assert "fast_domain.assets.tasks" in packages
        assert "fast_domain.tasks" in packages
        assert "fast_domain.invoke.tasks" in packages
        assert "fast_domain.auth.tasks" in packages
        assert "fast_domain.arq.tasks" in packages
        assert "fast_domain.info.tasks" in packages
        assert packages.index("fast_domain.auth.tasks") < packages.index("fast_domain.arq.tasks")
        assert packages.index("fast_domain.tasks") < packages.index("fast_domain.arq.tasks")
        assert packages.index("fast_domain.invoke.tasks") < packages.index("fast_domain.arq.tasks")
        assert packages.index("fast_domain.tasks") < packages.index("fast_domain.info.tasks")

    def test_assets_tasks_are_registered_under_assets_namespace(self, monkeypatch):
        """Assets lifecycle tasks should be discoverable under the assets namespace."""
        from fast_domain.config import config
        monkeypatch.setattr(config.tasks, "task_packages", None)
        monkeypatch.setattr(config.tasks, "enable", False)
        monkeypatch.setattr(config.auth, "enable", False)
        monkeypatch.setattr(config.arq, "enable", False)
        monkeypatch.setattr(config.info, "enable", False)
        monkeypatch.setattr(config.assets, "enable", True)
        collection = load_tasks_from_config()

        assert "assets.purge" in collection.task_names
        assert "assets.restore" in collection.task_names
        assert "assets.verify" in collection.task_names
        assert "assets.link.check-sites" in collection.task_names
        assert "assets.youtube.sync-thumbnails" in collection.task_names
        assert "assets.youtube.download" in collection.task_names

        snapshot = _collect_snapshot_from_collection(collection)
        health_names = {item["name"] for item in snapshot.health_metadata_payload}
        api_names = {item["name"] for item in snapshot.api_metadata_payload}
        maintenance_tasks = {
            "assets.verify-failed",
            "assets.link.check-sites-failed",
            "assets.link.sync-screenshots-failed",
            "assets.youtube.sync-thumbnails-failed",
        }
        assert maintenance_tasks <= health_names
        assert maintenance_tasks.isdisjoint(api_names)

    def test_arq_tasks_are_only_registered_under_tasks_namespace(self, monkeypatch):
        """Arq worker tasks should not be duplicated at the collection root."""
        from fast_domain.config import config
        monkeypatch.setattr(config.tasks, "task_packages", None)
        monkeypatch.setattr(config.tasks, "enable", True)
        monkeypatch.setattr(config.auth, "enable", True)
        monkeypatch.setattr(config.arq, "enable", True)
        monkeypatch.setattr(config.info, "enable", True)
        monkeypatch.setattr(config.assets, "enable", False)
        collection = load_tasks_from_config()

        assert "worker-start" not in collection.task_names
        assert "worker-start-no-cron" not in collection.task_names
        assert "tasks.worker-start" in collection.task_names
        assert "tasks.worker-start-no-cron" in collection.task_names
        assert "tasks.refresh-registry" in collection.task_names
        assert "tasks.list-cron" in collection.task_names
        assert "tasks.cleanup-task-logs" in collection.task_names

    def test_list_tasks_from_config_returns_namespaced_tasks(self):
        @task
        def nightly_cleanup(c):
            pass

        collection = Collection()
        sub_collection = Collection()
        sub_collection.add_task(nightly_cleanup, name="nightly-cleanup")
        collection.add_collection(sub_collection, name="cronified")

        from unittest.mock import patch

        with patch(
            "fast_domain.invoke.loader._load_tasks_from_packages",
            return_value=collection,
        ):
            tasks = list_tasks_from_config()

        task_names = [name for name, _task in tasks]

        assert "cronified.nightly-cleanup" in task_names

    def test_load_task_collection_from_config_returns_collection(self):
        collection = load_task_collection_from_config()
        assert isinstance(collection, Collection)

    def test_discovery_strict_combines_model_and_task_package_failures(
        self, monkeypatch
    ):
        from fast_domain.config import config

        model_failure = DiscoveryFailure(
            target="myapp.models.broken",
            target_type="module",
            exception_type="ImportError",
            message="model import failed",
        )
        task_failure = DiscoveryFailure(
            target="myapp.tasks.broken",
            target_type="module",
            exception_type="ImportError",
            message="task import failed",
        )
        monkeypatch.setattr(config, "discovery_strict", True)
        monkeypatch.setattr(config, "get_task_packages", lambda: ["myapp.tasks"])
        monkeypatch.setattr(
            "repom.utility.load_models",
            lambda **_kwargs: [model_failure],
        )
        monkeypatch.setattr(
            "basekit.discovery.import_from_packages",
            lambda **_kwargs: [task_failure],
        )

        with pytest.raises(DiscoveryStrictError) as exc_info:
            load_tasks_from_config()

        assert [failure.target for failure in exc_info.value.failures] == [
            "myapp.models.broken",
            "myapp.tasks.broken",
        ]
        assert "ImportError: model import failed" in str(exc_info.value)
        assert "ImportError: task import failed" in str(exc_info.value)

    def test_task_package_import_failure_is_logged_and_skipped_by_default(
        self, monkeypatch, caplog
    ):
        from fast_domain.config import config

        failure = DiscoveryFailure(
            target="myapp.tasks.broken",
            target_type="module",
            exception_type="ImportError",
            message="task import failed",
        )
        monkeypatch.setattr(config, "discovery_strict", False)
        monkeypatch.setattr(config, "get_task_packages", lambda: ["myapp.tasks"])
        monkeypatch.setattr(loader, "_ensure_models_loaded_for_tasks", lambda: [])
        monkeypatch.setattr(
            "basekit.discovery.import_from_packages",
            lambda **_kwargs: [failure],
        )

        collection = load_task_collection_from_config()

        assert isinstance(collection, Collection)
        assert collection.task_names == {}
        assert "Failed to import task package 'myapp.tasks.broken'" in caplog.text

    def test_strict_task_package_outside_allowed_prefixes_fails_discovery(
        self, monkeypatch
    ):
        from fast_domain.config import config

        monkeypatch.setattr(config, "discovery_strict", True)
        monkeypatch.setattr(config, "get_task_packages", lambda: ["outside_tasks.pkg"])
        monkeypatch.setattr(loader, "_ensure_models_loaded_for_tasks", lambda: [])

        with pytest.raises(DiscoveryStrictError, match="outside_tasks.pkg") as exc_info:
            load_task_collection_from_config()

        assert [failure.target for failure in exc_info.value.failures] == [
            "outside_tasks.pkg"
        ]

    def test_task_package_outside_allowed_prefixes_is_logged_and_skipped_by_default(
        self, monkeypatch, caplog
    ):
        from fast_domain.config import config

        monkeypatch.setattr(config, "discovery_strict", False)
        monkeypatch.setattr(config, "get_task_packages", lambda: ["outside_tasks.pkg"])
        monkeypatch.setattr(loader, "_ensure_models_loaded_for_tasks", lambda: [])
        # Already imported elsewhere: a disallowed package must still not be collected.
        outside_module = types.ModuleType("outside_tasks.pkg")
        outside_module.__file__ = "outside_tasks/pkg.py"

        @task
        def outside_task(c):
            pass

        outside_task.body.__module__ = outside_module.__name__
        outside_module.outside_task = outside_task
        monkeypatch.setitem(sys.modules, outside_module.__name__, outside_module)

        collection = load_task_collection_from_config()

        assert isinstance(collection, Collection)
        assert collection.task_names == {}
        assert "Failed to import task package 'outside_tasks.pkg'" in caplog.text
        assert any(
            record.levelname == "ERROR"
            and record.task_discovery_failure["target"] == "outside_tasks.pkg"
            for record in caplog.records
        )

    def test_model_import_failure_is_logged_and_skipped_by_default(
        self, monkeypatch, caplog
    ):
        from fast_domain.config import config

        failure = DiscoveryFailure(
            target="myapp.models.broken",
            target_type="module",
            exception_type="ImportError",
            message="model import failed",
        )
        monkeypatch.setattr(config, "discovery_strict", False)
        monkeypatch.setattr(config, "get_task_packages", lambda: [])
        monkeypatch.setattr(
            "repom.utility.load_models",
            lambda **_kwargs: [failure],
        )

        collection = load_task_collection_from_config()

        assert isinstance(collection, Collection)
        assert "Failed to load models for invoke_tasks" in caplog.text
        assert "myapp.models.broken" in caplog.text


class TestModuleGrouping:
    """Coverage for package grouping before task collection."""

    def test_group_modules_by_task_package_uses_single_modules_pass(self):
        class CountingModules(OrderedDict):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.items_calls = 0

            def items(self):
                self.items_calls += 1
                return super().items()

        modules = CountingModules(
            [
                ("project.tasks", types.ModuleType("project.tasks")),
                ("project.tasks.ops", types.ModuleType("project.tasks.ops")),
                ("shared.tasks", types.ModuleType("shared.tasks")),
                ("shared.tasks.cleanup", types.ModuleType("shared.tasks.cleanup")),
                ("project.tasks_extra", types.ModuleType("project.tasks_extra")),
            ]
        )

        grouped = _group_modules_by_task_package(
            ["project.tasks", "shared.tasks"],
            modules=modules,
        )

        assert modules.items_calls == 1
        assert list(grouped) == ["project.tasks", "shared.tasks"]
        assert [name for name, _module in grouped["project.tasks"]] == [
            "project.tasks",
            "project.tasks.ops",
        ]
        assert [name for name, _module in grouped["shared.tasks"]] == [
            "shared.tasks",
            "shared.tasks.cleanup",
        ]

    def test_group_modules_by_root_tasks_package_requires_package_boundary(self):
        modules = OrderedDict(
            [
                ("tasks", types.ModuleType("tasks")),
                ("tasks.ops", types.ModuleType("tasks.ops")),
                ("tasks_extra", types.ModuleType("tasks_extra")),
                ("tasks_extra.ops", types.ModuleType("tasks_extra.ops")),
            ]
        )

        grouped = _group_modules_by_task_package(["tasks"], modules=modules)

        assert [name for name, _module in grouped["tasks"]] == [
            "tasks",
            "tasks.ops",
        ]


class TestLoadTasksFromPackages:
    """Coverage for collection naming behavior from grouped modules."""

    @pytest.fixture(autouse=True)
    def allow_stubbed_package_prefixes(self, monkeypatch):
        """Stubbed imports skip basekit's prefix check, but the loader pre-validates."""
        from fast_domain.config import config

        monkeypatch.setattr(
            config,
            "allowed_package_prefixes",
            config.allowed_package_prefixes | {"project.", "alpha.", "beta."},
        )

    def test_load_tasks_from_packages_combines_builtin_and_configured_prefixes(
        self,
        monkeypatch,
    ):
        from fast_domain.config import config

        captured = {}
        allowed_prefixes = {"consumer."}
        monkeypatch.setattr(config, "allowed_package_prefixes", allowed_prefixes)

        def capture_import_options(**kwargs):
            captured.update(kwargs)
            return []

        monkeypatch.setattr(
            "basekit.discovery.import_from_packages",
            capture_import_options,
        )

        list_tasks_from_packages(["consumer.tasks"])

        assert captured["allowed_prefixes"] == {
            "app.",
            "consumer.",
            "fast_domain.",
            "myapp.",
            "src.",
            "tasks",
            "tests.",
        }

    def test_load_tasks_from_packages_preserves_root_tasks_package_names(
        self,
        monkeypatch,
    ):
        @task
        def root_task(c):
            pass

        @task
        def nested_task(c):
            pass

        @task
        def unrelated_task(c):
            pass

        root_module = types.ModuleType("tasks")
        root_module.__file__ = "tasks/__init__.py"
        root_task.body.__module__ = root_module.__name__
        root_module.root_task = root_task

        nested_module = types.ModuleType("tasks.ops")
        nested_module.__file__ = "tasks/ops.py"
        nested_task.body.__module__ = nested_module.__name__
        nested_module.nested_task = nested_task

        unrelated_module = types.ModuleType("tasks_extra")
        unrelated_module.__file__ = "tasks_extra.py"
        unrelated_task.body.__module__ = unrelated_module.__name__
        unrelated_module.unrelated_task = unrelated_task

        monkeypatch.setitem(loader.sys.modules, "tasks", root_module)
        monkeypatch.setitem(loader.sys.modules, "tasks.ops", nested_module)
        monkeypatch.setitem(loader.sys.modules, "tasks_extra", unrelated_module)
        monkeypatch.setattr(
            "basekit.discovery.import_from_packages",
            lambda **_kwargs: [],
        )

        task_names = [name for name, _task in list_tasks_from_packages(["tasks"])]

        assert "root-task" in task_names
        assert "ops.nested-task" in task_names
        assert "unrelated-task" not in task_names

    def test_load_tasks_from_packages_preserves_nested_package_namespaces(
        self,
        monkeypatch,
    ):
        @task
        def ship_release(c):
            pass

        @task
        def rollback_release(c):
            pass

        deploy_module = types.ModuleType("project.tasks.ops.deploy")
        deploy_module.__file__ = "project/tasks/ops/deploy.py"
        ship_release.body.__module__ = deploy_module.__name__
        deploy_module.ship_release = ship_release

        rollback_module = types.ModuleType("project.tasks.ops.rollback")
        rollback_module.__file__ = "project/tasks/ops/rollback.py"
        rollback_release.body.__module__ = rollback_module.__name__
        rollback_module.rollback_release = rollback_release

        monkeypatch.setitem(
            loader.sys.modules,
            "project.tasks.ops.deploy",
            deploy_module,
        )
        monkeypatch.setitem(
            loader.sys.modules,
            "project.tasks.ops.rollback",
            rollback_module,
        )
        monkeypatch.setattr(
            "basekit.discovery.import_from_packages",
            lambda **_kwargs: [],
        )

        task_names = [
            name
            for name, _task in list_tasks_from_packages(["project.tasks"])
        ]

        assert "ops.deploy.ship-release" in task_names
        assert "ops.rollback.rollback-release" in task_names

    def test_load_tasks_from_packages_strips_only_the_package_prefix(self, monkeypatch):
        @task
        def backup_database(c):
            pass

        @task
        def deploy_release(c):
            pass

        database_module = types.ModuleType("tasks.db_tasks")
        database_module.__file__ = "tasks/db_tasks.py"
        backup_database.body.__module__ = database_module.__name__
        database_module.backup_database = backup_database

        deploy_module = types.ModuleType("tasks.subtasks.deploy")
        deploy_module.__file__ = "tasks/subtasks/deploy.py"
        deploy_release.body.__module__ = deploy_module.__name__
        deploy_module.deploy_release = deploy_release

        monkeypatch.setitem(loader.sys.modules, database_module.__name__, database_module)
        monkeypatch.setitem(loader.sys.modules, deploy_module.__name__, deploy_module)
        monkeypatch.setattr(
            "basekit.discovery.import_from_packages",
            lambda **_kwargs: [],
        )

        task_names = [name for name, _task in list_tasks_from_packages(["tasks"])]

        assert "db-tasks.backup-database" in task_names
        assert "subtasks.deploy.deploy-release" in task_names

    def test_load_tasks_from_packages_preserves_package_order(
        self,
        monkeypatch,
    ):
        @task
        def alpha_task(c):
            pass

        @task
        def beta_task(c):
            pass

        alpha_module = types.ModuleType("alpha.tasks")
        alpha_module.__file__ = "alpha/tasks/__init__.py"
        alpha_task.body.__module__ = alpha_module.__name__
        alpha_module.alpha_task = alpha_task

        beta_module = types.ModuleType("beta.tasks")
        beta_module.__file__ = "beta/tasks/__init__.py"
        beta_task.body.__module__ = beta_module.__name__
        beta_module.beta_task = beta_task

        monkeypatch.setitem(loader.sys.modules, "alpha.tasks", alpha_module)
        monkeypatch.setitem(loader.sys.modules, "beta.tasks", beta_module)
        monkeypatch.setattr(
            "basekit.discovery.import_from_packages",
            lambda **_kwargs: [],
        )

        task_names = [
            name
            for name, _task in list_tasks_from_packages(["beta.tasks", "alpha.tasks"])
        ]

        assert task_names.index("beta-task") < task_names.index("alpha-task")

    def test_load_tasks_from_packages_honors_skip_task_collection_flag(
        self,
        monkeypatch,
    ):
        @task
        def public_task(c):
            pass

        @task
        def skipped_task(c):
            pass

        public_module = types.ModuleType("project.tasks")
        public_module.__file__ = "project/tasks/__init__.py"
        public_task.body.__module__ = public_module.__name__
        public_module.public_task = public_task

        skipped_module = types.ModuleType("project.tasks.ops")
        skipped_module.__file__ = "project/tasks/ops.py"
        skipped_module.__fast_domain_skip_task_collection__ = True
        skipped_task.body.__module__ = skipped_module.__name__
        skipped_module.skipped_task = skipped_task

        monkeypatch.setitem(loader.sys.modules, "project.tasks", public_module)
        monkeypatch.setitem(loader.sys.modules, "project.tasks.ops", skipped_module)
        monkeypatch.setattr(
            "basekit.discovery.import_from_packages",
            lambda **_kwargs: [],
        )

        task_names = [
            name
            for name, _task in list_tasks_from_packages(["project.tasks"])
        ]

        assert "public-task" in task_names
        assert "ops.skipped-task" not in task_names

    def test_load_tasks_from_packages_ignores_re_exported_tasks(self, monkeypatch):
        @task
        def cleanup(c):
            pass

        package_module = types.ModuleType("project.tasks")
        package_module.__file__ = "project/tasks/__init__.py"
        package_module.cleanup = cleanup

        cleanup_module = types.ModuleType("project.tasks.cleanup")
        cleanup_module.__file__ = "project/tasks/cleanup.py"
        cleanup.body.__module__ = cleanup_module.__name__
        cleanup_module.cleanup = cleanup

        monkeypatch.setitem(loader.sys.modules, "project.tasks", package_module)
        monkeypatch.setitem(loader.sys.modules, "project.tasks.cleanup", cleanup_module)
        monkeypatch.setattr(
            "basekit.discovery.import_from_packages",
            lambda **_kwargs: [],
        )

        tasks = list_tasks_from_packages(["project.tasks"])

        assert tasks == [("cleanup.cleanup", cleanup)]

    def test_load_tasks_from_packages_accepts_deliberate_root_alias(self, monkeypatch):
        @task
        def server(c):
            pass

        package_module = types.ModuleType("project.tasks")
        package_module.__file__ = "project/tasks/__init__.py"
        server.__fast_domain_declaring_module__ = package_module.__name__
        package_module.server = server

        ops_module = types.ModuleType("project.tasks.ops")
        ops_module.__file__ = "project/tasks/ops.py"
        ops_module.__fast_domain_skip_task_collection__ = True
        server.body.__module__ = ops_module.__name__
        ops_module.server = server

        monkeypatch.setitem(loader.sys.modules, "project.tasks", package_module)
        monkeypatch.setitem(loader.sys.modules, "project.tasks.ops", ops_module)
        monkeypatch.setattr(
            "basekit.discovery.import_from_packages",
            lambda **_kwargs: [],
        )

        tasks = list_tasks_from_packages(["project.tasks"])

        assert tasks == [("server", server)]
