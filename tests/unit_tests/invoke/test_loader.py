"""Unit tests for the invoke task loader."""

from invoke import Collection

from fast_domain.invoke import task
from fast_domain.invoke.loader import (
    list_tasks_from_config,
    load_task_collection_from_config,
    load_tasks_from_config,
)


class TestLoadTasksFromConfig:
    """Coverage for package-based task loading."""

    def test_load_tasks_from_config_without_task_packages(self):
        """No enabled packages should produce an empty collection."""
        from fast_domain.config import config

        original_packages = config.tasks.task_packages
        original_tasks_enable = config.tasks.enable
        original_auth_enable = config.auth.enable
        original_arq_enable = config.arq.enable
        original_assets_enable = config.assets.enable
        original_info_enable = config.info.enable
        config.tasks.task_packages = None
        config.tasks.enable = False
        config.auth.enable = False
        config.arq.enable = False
        config.assets.enable = False
        config.info.enable = False

        try:
            ns = load_tasks_from_config()

            from invoke import Program

            collection = ns.namespace if isinstance(ns, Program) else ns

            assert collection is not None
            assert len(collection.collections) == 0
        finally:
            config.tasks.task_packages = original_packages
            config.tasks.enable = original_tasks_enable
            config.auth.enable = original_auth_enable
            config.arq.enable = original_arq_enable
            config.assets.enable = original_assets_enable
            config.info.enable = original_info_enable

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

    def test_assets_tasks_are_registered_under_assets_namespace(self):
        """Assets lifecycle tasks should be discoverable under the assets namespace."""
        from invoke import Program

        from fast_domain.config import config

        original_packages = config.tasks.task_packages
        original_tasks_enable = config.tasks.enable
        original_auth_enable = config.auth.enable
        original_arq_enable = config.arq.enable
        original_info_enable = config.info.enable
        original_assets_enable = config.assets.enable
        config.tasks.task_packages = None
        config.tasks.enable = False
        config.auth.enable = False
        config.arq.enable = False
        config.info.enable = False
        config.assets.enable = True

        try:
            ns = load_tasks_from_config()
            collection = ns.namespace if isinstance(ns, Program) else ns

            assert "assets.purge" in collection.task_names
            assert "assets.restore" in collection.task_names
            assert "assets.verify" in collection.task_names
            assert "assets.link.check-sites" in collection.task_names
            assert "assets.youtube.sync-thumbnails" in collection.task_names
            assert "assets.youtube.download" in collection.task_names
        finally:
            config.tasks.task_packages = original_packages
            config.tasks.enable = original_tasks_enable
            config.auth.enable = original_auth_enable
            config.arq.enable = original_arq_enable
            config.info.enable = original_info_enable
            config.assets.enable = original_assets_enable

    def test_arq_tasks_are_only_registered_under_tasks_namespace(self):
        """Arq worker tasks should not be duplicated at the collection root."""
        from invoke import Program

        from fast_domain.config import config

        original_packages = config.tasks.task_packages
        original_tasks_enable = config.tasks.enable
        original_auth_enable = config.auth.enable
        original_arq_enable = config.arq.enable
        original_info_enable = config.info.enable
        original_assets_enable = config.assets.enable
        config.tasks.task_packages = None
        config.tasks.enable = True
        config.auth.enable = True
        config.arq.enable = True
        config.info.enable = True
        config.assets.enable = False

        try:
            ns = load_tasks_from_config()
            collection = ns.namespace if isinstance(ns, Program) else ns

            assert "worker-start" not in collection.task_names
            assert "worker-start-no-cron" not in collection.task_names
            assert "tasks.worker-start" in collection.task_names
            assert "tasks.worker-start-no-cron" in collection.task_names
            assert "tasks.refresh-registry" in collection.task_names
            assert "tasks.list-cron" in collection.task_names
            assert "tasks.cleanup-task-logs" in collection.task_names
        finally:
            config.tasks.task_packages = original_packages
            config.tasks.enable = original_tasks_enable
            config.auth.enable = original_auth_enable
            config.arq.enable = original_arq_enable
            config.info.enable = original_info_enable
            config.assets.enable = original_assets_enable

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
