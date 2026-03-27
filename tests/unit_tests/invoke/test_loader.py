"""Invoke タスクローダーの単体テスト"""

import pytest
from fast_domain.invoke.loader import load_tasks_from_config


class TestLoadTasksFromConfig:
    """load_tasks_from_config のテスト（package-based loading のみ）"""

    def test_load_tasks_from_config_without_task_packages(self):
        """task_packages が設定されていない場合は空のコレクションを返す"""
        from fast_domain.config import config

        original_packages = config.tasks.task_packages
        original_tasks_enable = config.tasks.enable
        original_arq_enable = config.arq.enable
        original_assets_enable = config.assets.enable
        original_info_enable = config.info.enable
        config.tasks.task_packages = None
        config.tasks.enable = False
        config.arq.enable = False
        config.assets.enable = False
        config.info.enable = False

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
            config.tasks.enable = original_tasks_enable
            config.arq.enable = original_arq_enable
            config.assets.enable = original_assets_enable
            config.info.enable = original_info_enable

    def test_get_task_packages_auto_includes_arq_and_info_when_enabled(self):
        """get_task_packages() が arq/info の組み込みタスクを自動追加する"""
        from fast_domain.config import FastDomainConfig
        from fast_domain.config_hook import hook_config

        cfg = FastDomainConfig()
        cfg = hook_config(cfg)

        # hook_config 後: tasks.enable=True。
        # fast_domain.tasks は FeatureDeclaration から自動追加される。
        # arq/info の組み込みタスクが feature 解決で追加される
        packages = cfg.get_task_packages()

        assert "fast_domain.tasks" in packages
        assert "fast_domain.arq.tasks" in packages
        assert "fast_domain.info.tasks" in packages
        # manual が先行する
        assert packages.index("fast_domain.tasks") < packages.index("fast_domain.arq.tasks")
        assert packages.index("fast_domain.tasks") < packages.index("fast_domain.info.tasks")
