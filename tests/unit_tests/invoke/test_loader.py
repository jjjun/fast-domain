"""Invoke タスクローダーの単体テスト"""

import pytest
from fast_domain.invoke.loader import load_tasks_from_config


class TestLoadTasksFromConfig:
    """load_tasks_from_config のテスト（package-based loading のみ）"""

    def test_load_tasks_from_config_without_task_packages(self):
        """task_packages が設定されていない場合は空のコレクションを返す"""
        from fast_domain.config import config

        original_packages = config.tasks.task_packages
        config.tasks.task_packages = None

        try:
            ns = load_tasks_from_config()

            # Program の場合は namespace を取得
            from invoke import Program
            collection = ns.namespace if isinstance(ns, Program) else ns

            # 空のコレクションが返される
            assert collection is not None
            assert len(collection.collections) == 0
        finally:
            config.tasks.task_packages = original_packages

    def test_load_tasks_from_config_includes_assets_task_package_from_config(self):
        """fast-domain の既定 task_packages に assets tasks が含まれる"""
        from fast_domain.config import FastDomainConfig
        from fast_domain.config_hook import hook_config

        cfg = FastDomainConfig()
        cfg = hook_config(cfg)

        packages = cfg.tasks.get_task_packages()

        assert packages == [
            "fast_domain.tasks",
            "fast_domain.assets.tasks",
            "fast_domain.info.tasks",
        ]
