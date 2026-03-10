"""Invoke Executor with task tracking to database"""
import io
import os
import sys
import logging
from typing import Any, Dict, Optional, Tuple, Union

from invoke import Executor, Task
from invoke.parser import ParserContext
from invoke.runners import Result

from fast_domain.invoke.manager import TaskLogManager, TaskAlreadyRunningError

logger = logging.getLogger(__name__)


class TrackedExecutor(Executor):
    """Invoke タスクの実行状態を DB に記録する Executor

    使い方:
        from fast_domain.invoke.loader import load_tasks_from_config

        # Config で enable_tracking=True にする
        ns = load_tasks_from_config()

        # タスクは自動的に追跡される
        @task
        def my_task(c):
            c.run("echo hello")
    """

    def __init__(self, collection, config=None, core=None):
        super().__init__(collection, config, core)

        # Config から設定を取得
        # loaderがcollectionに保存したfast_domainのConfigを取得
        fd_config = getattr(collection, "_fast_domain_config", None)
        task_config = getattr(fd_config, "tasks", None) if fd_config else None

        # TaskLogManager の設定を準備
        settings = {
            "enable_tracking": True,
            "enable_message_logging": getattr(task_config, "enable_message_logging", True) if task_config else True,
            "check_duplicate": getattr(task_config, "check_duplicate", True) if task_config else True,
            "block_without_psutil": getattr(task_config, "block_without_psutil", True) if task_config else True,
        }
        self.task_log_manager = TaskLogManager(settings)
        # enable_message_logging をインスタンス変数として保持（execute メソッドで使用）
        self.enable_message_logging = settings["enable_message_logging"]

    def execute(
        self,
        *tasks: Union[str, Tuple[str, Dict[str, Any]], ParserContext]
    ) -> Dict[Task, Result]:
        """タスク実行をオーバーライドして DB に記録

        Args:
            *tasks: タスク定義のリスト。各要素は以下のいずれか:
                - str: タスク名
                - Tuple[str, Dict]: (タスク名, kwargs)
                - ParserContext: CLI からパースされたコンテキスト

        Returns:
            Dict[Task, Result]: 実行されたタスクと結果のマッピング
        """
        # normalize() でタスクリストを解析
        calls = self.normalize(tasks)

        # 事前処理: 各タスクの DB レコードを作成
        # should_track=True のタスクのみ TaskLog を作成
        task_log_ids = {}
        for call in calls:
            task_name = call.called_as or call.task.name
            # タスクの should_track 属性をチェック（デフォルト: False）
            should_track = getattr(call.task, 'should_track', False)

            if should_track:
                task_log_id = self.task_log_manager.create(task_name)
                task_log_ids[task_name] = task_log_id

        # stdout/stderr キャプチャの準備
        original_stdout = sys.stdout
        original_stderr = sys.stderr
        buffer = io.StringIO()

        if self.enable_message_logging:
            sys.stdout = self._create_tee(original_stdout, buffer)
            sys.stderr = self._create_tee(original_stderr, buffer)

        try:
            # 親クラスの execute() でタスク実行
            results = super().execute(*tasks)

            # 成功時の処理: TaskLog を作成したタスクのみ更新
            for task_name, task_log_id in task_log_ids.items():
                self.task_log_manager.update_success(task_log_id, buffer.getvalue())

            return results

        except Exception as e:
            # エラー時の処理: TaskLog を作成したタスクのみ更新
            # 複数タスク実行時は最後のタスクが失敗したと仮定
            for task_name, task_log_id in task_log_ids.items():
                self.task_log_manager.update_error(task_log_id, e, buffer.getvalue())
            raise

        finally:
            # stdout/stderr を元に戻す
            if self.enable_message_logging:
                sys.stdout = original_stdout
                sys.stderr = original_stderr

            # TaskLog を作成したタスクのみ is_running を False に更新
            for task_log_id in task_log_ids.values():
                self.task_log_manager.finalize(task_log_id)

    def _create_tee(self, original_stream, buffer):
        """ストリームを画面とバッファの両方に出力する Tee を作成"""
        class Tee:
            def __init__(self, original):
                self.original = original

            def write(self, data):
                self.original.write(data)
                buffer.write(data)

            def flush(self):
                self.original.flush()
                buffer.flush()

        return Tee(original_stream)
