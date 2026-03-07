"""Invoke Executor with task tracking to database"""
import io
import os
import sys
import traceback
import logging
from typing import Any, Dict, Optional, Tuple, Union

from invoke import Executor, Task
from invoke.parser import ParserContext
from invoke.runners import Result
from sqlalchemy.exc import OperationalError

from fast_domain.invoke.repository import TaskLogRepository

try:
    import psutil
except ImportError:
    psutil = None

from fast_domain.invoke.models import TaskLog

logger = logging.getLogger(__name__)


class TaskAlreadyRunningError(Exception):
    """タスクが既に実行中の場合のエラー"""

    pass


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
        if task_config:
            self.enable_message_logging = getattr(task_config, "enable_message_logging", True)
            self.check_duplicate = getattr(task_config, "check_duplicate", True)
            self.block_without_psutil = getattr(task_config, "block_without_psutil", True)
        else:
            # デフォルト値
            self.enable_message_logging = True
            self.check_duplicate = True
            self.block_without_psutil = True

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
                task_log_id = self._create_task_log(task_name)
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
                self._update_task_log_success(task_log_id, buffer.getvalue())

            return results

        except Exception as e:
            # エラー時の処理: TaskLog を作成したタスクのみ更新
            # 複数タスク実行時は最後のタスクが失敗したと仮定
            for task_name, task_log_id in task_log_ids.items():
                self._update_task_log_error(task_log_id, e, buffer.getvalue())
            raise

        finally:
            # stdout/stderr を元に戻す
            if self.enable_message_logging:
                sys.stdout = original_stdout
                sys.stderr = original_stderr

            # TaskLog を作成したタスクのみ is_running を False に更新
            for task_log_id in task_log_ids.values():
                self._finalize_task_log(task_log_id)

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

    def _create_task_log(self, task_name: str) -> int:
        """TaskLog を作成して ID を返す

        Args:
            task_name: タスク名

        Returns:
            int: 作成された TaskLog の ID

        Raises:
            TaskAlreadyRunningError: タスクが既に実行中の場合
        """
        try:
            with self._get_db_session() as session:
                repo = TaskLogRepository(session=session)

                # 重複実行チェック
                if self.check_duplicate:
                    prev_log = repo.get_latest_by_task_name(task_name)

                    if prev_log and prev_log.is_running:
                        # psutil でプロセスが本当に実行中かチェック
                        if psutil is not None:
                            try:
                                process = psutil.Process(prev_log.pid)
                                if process.is_running():
                                    raise TaskAlreadyRunningError(
                                        f"Task '{task_name}' is already running (PID: {prev_log.pid})"
                                    )
                            except (psutil.NoSuchProcess, ProcessLookupError):
                                # プロセスが存在しない場合は続行
                                prev_log.is_running = False
                                # 変更は transaction context で自動 commit される
                        else:
                            message = (
                                f"psutil not installed. Cannot check if task '{task_name}'"
                                " is really running because previous log is marked as running."
                            )
                            if self.block_without_psutil:
                                raise TaskAlreadyRunningError(message)
                            logger.warning(message + " Proceeding because block_without_psutil=False.")

                # 新しい TaskLog レコードを作成
                task_log = repo.create_task_log(task_name)
                return task_log.id

        except OperationalError:
            # テーブルが存在しない場合は作成
            with self._get_db_session() as session:
                TaskLog.__table__.create(bind=session.bind, checkfirst=True)

            # 再度実行
            with self._get_db_session() as session:
                repo = TaskLogRepository(session=session)
                task_log = repo.create_task_log(task_name)
                return task_log.id

    def _update_task_log_success(self, task_log_id: int, message: str) -> None:
        """タスク実行成功時に TaskLog を更新

        Args:
            task_log_id: TaskLog の ID
            message: 標準出力/エラーの内容
        """
        if not self.enable_message_logging or not message:
            return

        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if log:
                log.message = message
                # Transaction context が自動で commit する

    def _update_task_log_error(self, task_log_id: int, exception: Exception, message: str) -> None:
        """タスク実行失敗時に TaskLog を更新

        Args:
            task_log_id: TaskLog の ID
            exception: 発生した例外
            message: 標準出力/エラーの内容
        """
        error_type = type(exception).__name__
        tb_message = traceback.format_exc()
        message_content = message if self.enable_message_logging else ""

        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if log:
                log.error_type = error_type
                log.message = message_content
                option_json = log.option_json or {}
                option_json["traceback"] = tb_message
                log.option_json = option_json
                # Transaction context が自動で commit する

        logger.error(f"Task failed: {error_type}")

    def _finalize_task_log(self, task_log_id: int) -> None:
        """タスク実行終了時に is_running を False に更新

        Args:
            task_log_id: TaskLog の ID
        """
        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if log:
                log.is_running = False
                # Transaction context が自動で commit する

    @staticmethod
    def _get_db_session():
        from repom.database import _db_manager

        # Reuse global manager so test/runtime share the same configured engine.
        return _db_manager.get_sync_transaction()
