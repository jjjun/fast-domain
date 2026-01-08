"""Invoke タスクローダーの単体テスト"""

import pytest
from pathlib import Path
from fast_domain.invoke import load_tasks_from_directory, load_tasks_from_config


class TestLoadTasksFromConfig:
    """load_tasks_from_config のテスト"""

    def test_load_tasks_from_config(self):
        """config から タスクを読み込む"""
        from fast_domain import config

        task_dir = Path(__file__).parent.parent.parent / "fixtures" / "invoke_tasks"

        # config に設定
        original_dir = config.tasks.task_directory
        config.tasks.task_directory = str(task_dir)
        config.tasks.recursive = False

        try:
            ns = load_tasks_from_config()

            # コレクションが取得できる
            assert ns is not None

            # Program の場合は namespace を取得
            from invoke import Program
            collection = ns.namespace if isinstance(ns, Program) else ns

            # cleanup, report, backup のコレクションが存在する
            assert 'cleanup' in collection.collections
            assert 'report' in collection.collections
            assert 'backup' in collection.collections
        finally:
            # テスト後に元に戻す
            config.tasks.task_directory = original_dir

    def test_load_tasks_from_config_with_recursive(self):
        """config で recursive=True を設定"""
        from fast_domain import config

        task_dir = Path(__file__).parent.parent.parent / "fixtures" / "invoke_tasks"

        original_dir = config.tasks.task_directory
        original_recursive = config.tasks.recursive

        config.tasks.task_directory = str(task_dir)
        config.tasks.recursive = True

        try:
            ns = load_tasks_from_config()

            # Program の場合は namespace を取得
            from invoke import Program
            collection = ns.namespace if isinstance(ns, Program) else ns

            # subdir の中の nested タスクも読み込まれる
            assert 'subdir' in collection.collections
        finally:
            config.tasks.task_directory = original_dir
            config.tasks.recursive = original_recursive

    def test_load_tasks_from_config_with_namespace_name(self):
        """config で namespace_name を設定"""
        from fast_domain import config

        task_dir = Path(__file__).parent.parent.parent / "fixtures" / "invoke_tasks"

        original_dir = config.tasks.task_directory
        original_namespace = config.tasks.namespace_name

        config.tasks.task_directory = str(task_dir)
        config.tasks.namespace_name = 'mine'

        try:
            ns = load_tasks_from_config()

            # Program の場合は namespace を取得
            from invoke import Program
            collection = ns.namespace if isinstance(ns, Program) else ns

            # namespace 名が設定されている
            assert collection.name == 'mine'
        finally:
            config.tasks.task_directory = original_dir
            config.tasks.namespace_name = original_namespace

    def test_load_tasks_from_config_without_task_directory(self):
        """task_directory が設定されていない場合"""
        from fast_domain import config

        original_dir = config.tasks.task_directory
        config.tasks.task_directory = None

        try:
            ns = load_tasks_from_config()

            # Program の場合は namespace を取得
            from invoke import Program
            collection = ns.namespace if isinstance(ns, Program) else ns

            # 空のコレクションが返される
            assert collection is not None
            assert len(collection.collections) == 0
        finally:
            config.tasks.task_directory = original_dir

    def test_load_tasks_from_config_with_relative_path(self):
        """相対パスを指定した場合"""
        from fast_domain import config

        original_dir = config.tasks.task_directory

        # 相対パスを設定
        config.tasks.task_directory = "tests/fixtures/invoke_tasks"
        config.tasks.recursive = False

        try:
            ns = load_tasks_from_config()

            # Program の場合は namespace を取得
            from invoke import Program
            collection = ns.namespace if isinstance(ns, Program) else ns

            # コレクションが取得できる
            assert collection is not None
            assert 'cleanup' in collection.collections
        finally:
            config.tasks.task_directory = original_dir


class TestLoadTasksFromDirectory:
    """load_tasks_from_directory のテスト"""

    def test_load_tasks_from_directory(self):
        """タスクディレクトリからタスクを読み込む"""
        task_dir = Path(__file__).parent.parent.parent / "fixtures" / "invoke_tasks"

        ns = load_tasks_from_directory(task_dir)

        # コレクションが取得できる
        assert ns is not None

        # cleanup, report, backup のコレクションが存在する
        assert 'cleanup' in ns.collections
        assert 'report' in ns.collections
        assert 'backup' in ns.collections

        # cleanup タスク
        cleanup_ns = ns.collections['cleanup']
        assert 'old-files' in cleanup_ns.tasks
        assert 'temp-data' in cleanup_ns.tasks
        assert 'cache' in cleanup_ns.tasks

        # report タスク
        report_ns = ns.collections['report']
        assert 'generate' in report_ns.tasks
        assert 'send-email' in report_ns.tasks

        # backup タスク
        backup_ns = ns.collections['backup']
        assert 'database' in backup_ns.tasks
        assert 'files' in backup_ns.tasks

    def test_task_names_converted_to_kebab_case(self):
        """タスク名がケバブケースに変換される"""
        task_dir = Path(__file__).parent.parent.parent / "fixtures" / "invoke_tasks"

        ns = load_tasks_from_directory(task_dir)

        # snake_case -> kebab-case 変換を確認
        cleanup_ns = ns.collections['cleanup']
        assert 'old-files' in cleanup_ns.tasks  # old_files -> old-files
        assert 'temp-data' in cleanup_ns.tasks  # temp_data -> temp-data

        report_ns = ns.collections['report']
        assert 'send-email' in report_ns.tasks  # send_email -> send-email

    def test_load_tasks_recursive(self):
        """サブディレクトリも含めて再帰的に読み込む"""
        task_dir = Path(__file__).parent.parent.parent / "fixtures" / "invoke_tasks"

        ns = load_tasks_from_directory(task_dir, recursive=True)

        # subdir の中の nested タスクも読み込まれる
        assert 'subdir' in ns.collections
        subdir_ns = ns.collections['subdir']
        assert 'nested' in subdir_ns.collections
        nested_ns = subdir_ns.collections['nested']
        assert 'nested-task' in nested_ns.tasks

    def test_same_module_name_in_different_subdirectories(self):
        """同名モジュールがサブディレクトリにあっても衝突しない"""
        task_dir = Path(__file__).parent.parent.parent / "fixtures" / "invoke_tasks"

        ns = load_tasks_from_directory(task_dir, recursive=True)

        # ルートとサブディレクトリ両方の cleanup が存在する
        assert 'cleanup' in ns.collections
        assert 'subdir' in ns.collections

        root_cleanup_ns = ns.collections['cleanup']
        subdir_ns = ns.collections['subdir']

        assert 'cleanup' in subdir_ns.collections
        subdir_cleanup_ns = subdir_ns.collections['cleanup']

        # それぞれのタスクが保持されている
        assert 'old-files' in root_cleanup_ns.tasks
        assert 'nested-clean' in subdir_cleanup_ns.tasks

    def test_load_tasks_non_recursive(self):
        """デフォルトではサブディレクトリは読み込まない"""
        task_dir = Path(__file__).parent.parent.parent / "fixtures" / "invoke_tasks"

        ns = load_tasks_from_directory(task_dir, recursive=False)

        # subdir は読み込まれない
        assert 'subdir' not in ns.collections

    def test_load_tasks_with_namespace_name(self):
        """namespace_name を指定してコレクションを作成"""
        task_dir = Path(__file__).parent.parent.parent / "fixtures" / "invoke_tasks"

        ns = load_tasks_from_directory(task_dir, namespace_name='mine')

        # 最上位の namespace 名が設定される
        assert ns.name == 'mine'

    def test_load_tasks_from_nonexistent_directory(self):
        """存在しないディレクトリを指定した場合"""
        task_dir = Path("/nonexistent/directory")

        ns = load_tasks_from_directory(task_dir)

        # 空のコレクションが返される
        assert ns is not None
        assert len(ns.collections) == 0
        assert len(ns.tasks) == 0

    def test_load_tasks_from_file_path(self):
        """ファイルパスを指定した場合"""
        task_file = Path(__file__).parent.parent.parent / "fixtures" / "invoke_tasks" / "cleanup.py"

        ns = load_tasks_from_directory(task_file)

        # 空のコレクションが返される（ディレクトリではないため）
        assert ns is not None
        assert len(ns.collections) == 0
        assert len(ns.tasks) == 0

    def test_task_can_be_called(self):
        """読み込んだタスクを実行できる"""
        task_dir = Path(__file__).parent.parent.parent / "fixtures" / "invoke_tasks"

        ns = load_tasks_from_directory(task_dir)

        # cleanup.old-files タスクを取得
        cleanup_ns = ns.collections['cleanup']
        old_files_task = cleanup_ns.tasks['old-files']

        # タスクが呼び出し可能
        assert callable(old_files_task)

        # タスクにドキュメントがある
        assert old_files_task.__doc__ == "古いファイルを削除"
