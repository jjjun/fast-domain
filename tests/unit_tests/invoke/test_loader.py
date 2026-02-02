"""Invoke タスクローダーの単体テスト"""

import pytest
from fast_domain.invoke.loader import load_tasks_from_config


class TestLoadTasksFromConfig:
    """load_tasks_from_config のテスト（package-based loading のみ）"""

    def test_load_tasks_from_config_without_task_packages(self):
        """task_packages が設定されていない場合は空のコレクションを返す"""
        from fast_domain import config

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
