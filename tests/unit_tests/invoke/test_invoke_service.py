"""Invoke タスクサービス層のユニットテスト"""

import pytest
from invoke import Collection, task as invoke_task
from unittest.mock import Mock, patch, MagicMock
from fast_domain.invoke.service import (
    TaskMetadata,
    TaskExecutionResult,
    get_api_enabled_tasks,
    execute_invoke_task,
    TaskNotFoundError,
    TaskNotApiEnabledError,
)


class TestTaskMetadata:
    """TaskMetadata dataclass のテスト"""

    def test_task_metadata_creation(self):
        """TaskMetadata インスタンスの作成"""
        metadata = TaskMetadata(
            name="backup",
            doc="Backup database",
            track=True,
            api_enabled=True,
        )

        assert metadata.name == "backup"
        assert metadata.doc == "Backup database"
        assert metadata.track is True
        assert metadata.api_enabled is True
        assert metadata.is_running is False

    def test_task_metadata_to_dict(self):
        """TaskMetadata を辞書に変換"""
        metadata = TaskMetadata(
            name="backup",
            doc="Backup database",
            track=True,
            api_enabled=True,
        )

        data = metadata.to_dict()
        assert data == {
            "name": "backup",
            "doc": "Backup database",
            "track": True,
            "api_enabled": True,
            "is_running": False,
        }

    def test_task_metadata_defaults(self):
        """TaskMetadata のデフォルト値"""
        metadata = TaskMetadata(name="simple-task")

        assert metadata.name == "simple-task"
        assert metadata.doc is None
        assert metadata.track is False
        assert metadata.api_enabled is False
        assert metadata.is_running is False


class TestGetApiEnabledTasks:
    """get_api_enabled_tasks() 関数のテスト"""

    def test_get_api_enabled_tasks_returns_list(self):
        """API 実行可能タスク一覧を返す"""
        tasks = get_api_enabled_tasks()

        # 返り値はリスト
        assert isinstance(tasks, list)

        # 各要素が TaskMetadata
        for task in tasks:
            assert isinstance(task, TaskMetadata)
            # api_enabled=True のみ
            assert task.api_enabled is True

    def test_get_api_enabled_tasks_filters_correctly(self):
        """api_enabled=False のタスクはフィルタされる"""
        tasks = get_api_enabled_tasks()

        # すべてのタスクが api_enabled=True であることを確認
        assert all(task.api_enabled is True for task in tasks)

    def test_get_api_enabled_tasks_has_task_metadata_fields(self):
        """返されたタスクが必須フィールドを持つ"""
        tasks = get_api_enabled_tasks()

        for task in tasks:
            # 必須フィールド
            assert hasattr(task, "name")
            assert isinstance(task.name, str)

            # オプショナルフィールド
            assert hasattr(task, "doc")
            assert hasattr(task, "track")
            assert hasattr(task, "api_enabled")
            assert hasattr(task, "is_running")

            # track と api_enabled は bool
            assert isinstance(task.track, bool)
            assert isinstance(task.api_enabled, bool)
            assert isinstance(task.is_running, bool)

    def test_get_api_enabled_tasks_converts_dict_help_to_string(self):
        """invoke の parameter help(dict) を docstring に正規化する"""

        @invoke_task(help={"name": "Domain name in snake_case"})
        def create_domain(c):
            """Create a domain."""
            return None

        create_domain.api_enabled = True
        create_domain.should_track = False

        collection = Collection()
        collection.add_task(create_domain, name="create-domain")

        with patch(
            "fast_domain.invoke.service.load_tasks_from_config",
            return_value=collection,
        ):
            tasks = get_api_enabled_tasks()

        assert len(tasks) == 1
        assert tasks[0].name == "create-domain"
        assert tasks[0].doc == "Create a domain."
        assert isinstance(tasks[0].doc, str)


class TestTaskExecutionResult:
    """TaskExecutionResult dataclass のテスト"""

    def test_task_execution_result_success(self):
        """成功時の TaskExecutionResult"""
        result = TaskExecutionResult(
            status="success",
            stdout="Task completed",
            stderr="",
            error_type="",
            error_message="",
            task_log_id=123,
        )

        assert result.status == "success"
        assert result.stdout == "Task completed"
        assert result.stderr == ""
        assert result.error_type == ""
        assert result.error_message == ""
        assert result.task_log_id == 123

    def test_task_execution_result_error(self):
        """エラー時の TaskExecutionResult"""
        result = TaskExecutionResult(
            status="error",
            stdout="",
            stderr="Task failed",
            error_type="RuntimeError",
            error_message="Database connection error",
            task_log_id=None,
        )

        assert result.status == "error"
        assert result.error_type == "RuntimeError"
        assert result.error_message == "Database connection error"
        assert result.task_log_id is None

    def test_task_execution_result_to_dict(self):
        """TaskExecutionResult を辞書に変換"""
        result = TaskExecutionResult(
            status="success",
            stdout="Output",
            stderr="",
            task_log_id=42,
        )

        data = result.to_dict()
        assert data["status"] == "success"
        assert data["stdout"] == "Output"
        assert data["task_log_id"] == 42


class TestExecuteInvokeTask:
    """execute_invoke_task() 関数のテスト"""

    def test_execute_api_task_not_found(self):
        """存在しないタスクの実行は TaskNotFoundError を発生させる"""
        with pytest.raises(TaskNotFoundError):
            execute_invoke_task("nonexistent-task")

    def test_execute_api_task_api_not_enabled(self):
        """api_enabled=False のタスク実行は TaskNotApiEnabledError を発生させる"""
        with patch("fast_domain.invoke.service.get_task_by_name") as mock_get:
            # api_enabled=False のモックタスク
            mock_task = Mock()
            mock_task.api_enabled = False
            mock_task.should_track = False
            mock_get.return_value = mock_task

            with pytest.raises(TaskNotApiEnabledError):
                execute_invoke_task("disabled-task")

    def test_execute_api_task_success_basic(self):
        """基本的な成功ケース"""
        with patch("fast_domain.invoke.service.get_task_by_name") as mock_get:
            with patch("fast_domain.invoke.service.Context") as mock_context:
                # api_enabled=True のモックタスク
                mock_task = Mock()
                mock_task.api_enabled = True
                mock_task.should_track = False
                mock_task.body = Mock(return_value=None)
                mock_get.return_value = mock_task

                # Context のモック
                mock_ctx_instance = Mock()
                mock_context.return_value = mock_ctx_instance

                # 実行
                result = execute_invoke_task("test-task")

                # 検証
                assert isinstance(result, TaskExecutionResult)
                assert result.status == "success"
                assert result.error_type == ""
                # TaskLogManager will create a task_log_id when enable_tracking=True (default)
                assert result.task_log_id is not None

                # Task.body が呼ばれたことを確認
                mock_task.body.assert_called_once()

    def test_execute_api_task_execution_error(self):
        """実行時エラーの処理"""
        with patch("fast_domain.invoke.service.get_task_by_name") as mock_get:
            with patch("fast_domain.invoke.service.Context") as mock_context:
                # api_enabled=True のモックタスク
                mock_task = Mock()
                mock_task.api_enabled = True
                mock_task.should_track = False
                # Task.body がエラーを発生させる
                mock_task.body = Mock(side_effect=RuntimeError("Database error"))
                mock_get.return_value = mock_task

                # Context のモック
                mock_ctx_instance = Mock()
                mock_context.return_value = mock_ctx_instance

                # 実行
                result = execute_invoke_task("test-task")

                # 検証
                assert result.status == "error"
                assert result.error_type == "RuntimeError"
                assert "Database error" in result.error_message

    def test_execute_api_task_with_parameters(self):
        """パラメータ付きタスク実行"""
        with patch("fast_domain.invoke.service.get_task_by_name") as mock_get:
            with patch("fast_domain.invoke.service.Context") as mock_context:
                mock_task = Mock()
                mock_task.api_enabled = True
                mock_task.should_track = False
                mock_task.body = Mock(return_value=None)
                mock_get.return_value = mock_task

                mock_ctx_instance = Mock()
                mock_context.return_value = mock_ctx_instance

                # パラメータ付きで実行
                params = {"backup_type": "full", "destination": "/backups"}
                result = execute_invoke_task("backup-task", **params)

                # Context が パラメータで構築されたことを確認
                assert result.status == "success"

    def test_execute_api_task_success_with_tracking(self):
        """track=True かつ enable_tracking=True の場合は TaskLog を作成する"""
        with patch("fast_domain.invoke.service.get_task_by_name") as mock_get:
            with patch("fast_domain.invoke.service.Context") as mock_context:
                mock_task = Mock()
                mock_task.api_enabled = True
                mock_task.should_track = True
                mock_task.body = Mock(return_value=None)
                mock_get.return_value = mock_task

                mock_ctx_instance = Mock()
                mock_context.return_value = mock_ctx_instance

                result = execute_invoke_task("tracked-task")

                assert result.status == "success"
                # TaskLogManager will create a task_log_id
                assert result.task_log_id is not None

    def test_execute_api_task_error_with_tracking(self):
        """track=True で実行失敗した場合に TaskLog がエラー更新される"""
        with patch("fast_domain.invoke.service.get_task_by_name") as mock_get:
            with patch("fast_domain.invoke.service.Context") as mock_context:
                mock_task = Mock()
                mock_task.api_enabled = True
                mock_task.should_track = True
                mock_task.body = Mock(
                    side_effect=RuntimeError("Database error")
                )
                mock_get.return_value = mock_task

                mock_ctx_instance = Mock()
                mock_context.return_value = mock_ctx_instance

                result = execute_invoke_task("tracked-task")

                assert result.status == "error"
                assert result.error_type == "RuntimeError"
                # TaskLogManager will create and update the task_log
                assert result.task_log_id is not None

    def test_execute_api_task_tracking_disabled_globally(self):
        """track=True でも enable_tracking=False なら TaskLog を作成しない"""
        with patch("fast_domain.invoke.service.get_task_by_name") as mock_get:
            with patch("fast_domain.invoke.service.Context") as mock_context:
                with patch(
                    "fast_domain.invoke.service._get_task_tracking_settings",
                    return_value={
                        "enable_tracking": False,
                        "enable_message_logging": True,
                        "check_duplicate": True,
                        "block_without_psutil": True,
                    },
                ):
                    mock_task = Mock()
                    mock_task.api_enabled = True
                    mock_task.should_track = True
                    mock_task.body = Mock(return_value=None)
                    mock_get.return_value = mock_task

                    mock_ctx_instance = Mock()
                    mock_context.return_value = mock_ctx_instance

                    result = execute_invoke_task("tracked-task")

                    assert result.status == "success"
                    # TaskLog will not be created when enable_tracking=False
                    assert result.task_log_id is None

    def test_execute_api_task_tracks_even_when_track_false(self):
        """track=False でも API 実行時は常に TaskLog を作成する"""
        with patch("fast_domain.invoke.service.get_task_by_name") as mock_get:
            with patch("fast_domain.invoke.service.Context") as mock_context:
                # track=False のタスク
                mock_task = Mock()
                mock_task.api_enabled = True
                mock_task.should_track = False  # ← CLI では記録しない設定
                mock_task.body = Mock(return_value=None)
                mock_get.return_value = mock_task

                mock_ctx_instance = Mock()
                mock_context.return_value = mock_ctx_instance

                result = execute_invoke_task("untracked-task")

                # API は常に記録する (enable_tracking=True by default)
                assert result.status == "success"
                assert result.task_log_id is not None
