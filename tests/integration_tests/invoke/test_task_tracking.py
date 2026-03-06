"""invoke タスク単位の TaskLog 保存制御テスト

このモジュールは fast_domain.invoke.task デコレータが
should_track 属性を正しく設定する動作を確認します。
"""

import pytest
from fast_domain.invoke import task


class TestTaskDecorator:
    """fast_domain.invoke.task デコレータのテスト"""

    def test_task_with_track_false_sets_should_track_false(self):
        """@task(track=False) は should_track=False を設定"""

        @task(track=False)
        def untracked(c):
            pass

        assert hasattr(untracked, 'should_track')
        assert untracked.should_track is False

    def test_task_with_track_true_sets_should_track_true(self):
        """@task(track=True) は should_track=True を設定"""

        @task(track=True)
        def tracked(c):
            pass

        assert hasattr(tracked, 'should_track')
        assert tracked.should_track is True

    def test_task_default_sets_should_track_false(self):
        """@task（パラメータなし）は should_track=False を設定（デフォルト）"""

        @task
        def default_task(c):
            pass

        assert hasattr(default_task, 'should_track')
        assert default_task.should_track is False

    def test_task_with_invoke_parameters(self):
        """invoke標準パラメータと track パラメータの併用"""

        @task(track=False, help="Custom help text")
        def custom_task(c):
            pass

        assert custom_task.should_track is False
        assert custom_task.help == "Custom help text"

    def test_task_with_name_parameter(self):
        """name パラメータとの併用"""

        @task(track=False, name="my-custom-name")
        def custom_named(c):
            pass

        assert custom_named.should_track is False
        assert custom_named.name == "my-custom-name"

    def test_task_callable_object_is_task_instance(self):
        """デコレータされたオブジェクトが invoke.Task インスタンス"""
        from invoke import Task

        @task
        def my_task(c):
            pass

        assert isinstance(my_task, Task)

    def test_task_preserves_function_docstring(self):
        """タスクの help に docstring が設定される"""

        @task(track=False, help="This is a documented task")
        def documented_task(c):
            """This is a documented task"""
            pass

        assert documented_task.help == "This is a documented task"
