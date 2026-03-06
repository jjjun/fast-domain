"""invoke タスク単位の TaskLog 保存制御テスト

このモジュールは fast_domain.invoke.task デコレータが
skip_tracking 属性を正しく設定する動作を確認します。
"""

import pytest
from fast_domain.invoke import task


class TestTaskDecorator:
    """fast_domain.invoke.task デコレータのテスト"""

    def test_task_with_log_false_sets_skip_tracking_true(self):
        """@task(log=False) は skip_tracking=True を設定"""
        
        @task(log=False)
        def untracked(c):
            pass

        assert hasattr(untracked, 'skip_tracking')
        assert untracked.skip_tracking is True

    def test_task_with_log_true_sets_skip_tracking_false(self):
        """@task(log=True) は skip_tracking=False を設定"""
        
        @task(log=True)
        def tracked(c):
            pass

        assert hasattr(tracked, 'skip_tracking')
        assert tracked.skip_tracking is False

    def test_task_default_sets_skip_tracking_false(self):
        """@task（パラメータなし）は skip_tracking=False を設定（デフォルト）"""
        
        @task
        def default_task(c):
            pass

        assert hasattr(default_task, 'skip_tracking')
        assert default_task.skip_tracking is False

    def test_task_with_invoke_parameters(self):
        """invoke標準パラメータと log パラメータの併用"""
        
        @task(log=False, help="Custom help text")
        def custom_task(c):
            pass

        assert custom_task.skip_tracking is True
        assert custom_task.help == "Custom help text"

    def test_task_with_name_parameter(self):
        """name パラメータとの併用"""
        
        @task(log=False, name="my-custom-name")
        def custom_named(c):
            pass

        assert custom_named.skip_tracking is True
        assert custom_named.name == "my-custom-name"

    def test_task_callable_object_is_task_instance(self):
        """デコレータされたオブジェクトが invoke.Task インスタンス"""
        from invoke import Task
        
        @task
        def my_task(c):
            pass

        assert isinstance(my_task, Task)

    def test_task_preserves_function_docstring(self):
        """タスクの docstring が保持される"""
        
        @task(log=False)
        def documented_task(c):
            """This is a documented task"""
            pass

        assert documented_task.help == "This is a documented task"
