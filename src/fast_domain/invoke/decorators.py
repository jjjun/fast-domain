"""Invoke タスク追跡デコレータ"""
import io
import os
import sys
import traceback
import logging
import inspect
from functools import wraps
from pathlib import Path
from typing import Optional, Callable
from sqlalchemy.exc import OperationalError

try:
    import psutil
except ImportError:
    psutil = None

from fast_domain.invoke.models import TaskLog

logger = logging.getLogger(__name__)


class TaskAlreadyRunningError(Exception):
    """タスクが既に実行中の場合のエラー"""

    pass


def _create_and_flush_task_log(session, task_name: str) -> TaskLog:
    """TaskLog を作成して flush までを行うヘルパー"""
    task_log = TaskLog(
        task_name=task_name,
        error_type="",
        message="",
        is_running=True,
        pid=os.getpid(),
    )
    session.add(task_log)
    session.flush()
    return task_log


def _supports_row_level_lock(session) -> bool:
    """セッションが行ロックをサポートしているか判定"""
    bind = getattr(session, "bind", None)
    dialect = getattr(bind, "dialect", None) if bind else None
    return bool(dialect and getattr(dialect, "supports_for_update", False))


def _get_latest_task_log(session, task_name: str) -> TaskLog | None:
    """最新の TaskLog を取得（可能なら行ロック付き）"""
    query = (
        session.query(TaskLog)
        .filter(TaskLog.task_name == task_name)
        .order_by(TaskLog.id.desc())
    )
    if _supports_row_level_lock(session):
        query = query.with_for_update()
    return query.first()


def _get_caller_file_stem(frame_depth: int = 2) -> Optional[str]:
    """呼び出し元のファイル名（拡張子なし）を取得

    Args:
        frame_depth: 遡るフレームの深さ（デフォルト: 2）

    Returns:
        ファイル名（拡張子なし）、取得できない場合は None
    """
    try:
        frame = inspect.currentframe()
        if frame is None:
            return None

        # frame_depth 分遡る
        for _ in range(frame_depth):
            if frame.f_back is None:
                return None
            frame = frame.f_back

        # __file__ を取得
        caller_file = frame.f_globals.get('__file__')
        if caller_file is None:
            return None

        # ファイル名（拡張子なし）を返す
        return Path(caller_file).stem

    except Exception:
        # 何らかのエラーが発生した場合は None を返す
        return None


def tracked_task(
    enable_message_logging: bool = True,
    check_duplicate: bool = True,
    block_without_psutil: bool = True,
    on_init: Optional[Callable] = None,
    on_cleanup: Optional[Callable] = None,
    on_error: Optional[Callable] = None,
    on_done: Optional[Callable] = None,
):
    """Invoke タスクの実行状態を DB に記録するデコレータ

    タスク名は自動的に「ファイル名.関数名」形式で生成されます。
    ファイル名が取得できない場合は関数名のみを使用します。

    @task と組み合わせて使用します:
        # tasks/rtx-1220.py
        @task
        @tracked_task()
        def save_dhcp(c):
            # タスク名: "rtx-1220.save_dhcp" として記録
            c.run("echo hello")

    Args:
        enable_message_logging: 標準出力を message フィールドに記録するか
        check_duplicate: 重複実行チェックを行うか
        block_without_psutil: psutil が無い場合に is_running=True を検知したらブロックするか
        on_init: 初期化時のコールバック関数
        on_cleanup: クリーンアップ時のコールバック関数
        on_error: エラー発生時のコールバック関数
        on_done: 完了時のコールバック関数

    Raises:
        TaskAlreadyRunningError: タスクが既に実行中の場合（check_duplicate=True 時）
    """

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            # タスク名を自動生成（ファイル名.関数名）
            file_stem = _get_caller_file_stem(frame_depth=2)
            if file_stem:
                _task_name = f"{file_stem}.{func.__name__}"
            else:
                # フォールバック: 関数名のみ
                _task_name = func.__name__

            # DB セッション取得（repom の DatabaseManager を使用）
            from repom.database import DatabaseManager

            _db_manager = DatabaseManager()

            # TaskLog レコードの作成と重複チェック
            task_log = None
            task_log_id = None
            try:
                with _db_manager.get_sync_transaction() as session:
                    # 重複実行チェック
                    if check_duplicate:
                        prev_log = _get_latest_task_log(session, _task_name)

                        if prev_log and prev_log.is_running:
                            # psutil でプロセスが本当に実行中かチェック
                            if psutil is not None:
                                try:
                                    process = psutil.Process(prev_log.pid)
                                    if process.is_running():
                                        raise TaskAlreadyRunningError(
                                            f"Task '{_task_name}' is already running (PID: {prev_log.pid})"
                                        )
                                except (psutil.NoSuchProcess, ProcessLookupError):
                                    # プロセスが存在しない場合は続行
                                    prev_log.is_running = False
                            else:
                                message = (
                                    f"psutil not installed. Cannot check if task '{_task_name}'"
                                    " is really running because previous log is marked as running."
                                )
                                if block_without_psutil:
                                    raise TaskAlreadyRunningError(message)
                                logger.warning(message + " Proceeding because block_without_psutil=False.")

                    # 新しい TaskLog レコードを作成
                    task_log = _create_and_flush_task_log(session, _task_name)
                    task_log_id = task_log.id  # ID を保存

            except OperationalError:
                # テーブルが存在しない場合は作成
                with _db_manager.get_sync_transaction() as session:
                    TaskLog.__table__.create(bind=session.bind, checkfirst=True)

                # 再度実行
                with _db_manager.get_sync_transaction() as session:
                    task_log = _create_and_flush_task_log(session, _task_name)
                    task_log_id = task_log.id  # ID を保存

            # 初期化コールバック
            if on_init:
                on_init(task_log_id, _task_name)

            # 標準出力・標準エラーキャプチャの準備
            original_stdout = sys.stdout
            original_stderr = sys.stderr
            buffer = io.StringIO()

            class Tee:
                """ストリームを画面とバッファの両方に出力"""

                def __init__(self, original_stream):
                    self.original_stream = original_stream

                def write(self, data):
                    self.original_stream.write(data)
                    buffer.write(data)

                def flush(self):
                    self.original_stream.flush()
                    buffer.flush()

            if enable_message_logging:
                sys.stdout = Tee(original_stdout)
                sys.stderr = Tee(original_stderr)

            stored_exception = None
            result = None

            try:
                # タスク実行
                result = func(*args, **kwargs)

                # 標準出力 / 標準エラーをメッセージに記録
                if enable_message_logging:
                    with _db_manager.get_sync_transaction() as session:
                        log = session.query(TaskLog).filter(TaskLog.id == task_log_id).first()
                        if log:
                            log.message = buffer.getvalue()

            except Exception as e:
                # 例外を保存
                stored_exception = e

                # エラー情報を記録
                error_type = type(e).__name__
                tb_message = traceback.format_exc()
                message_content = buffer.getvalue() if enable_message_logging else ""

                with _db_manager.get_sync_transaction() as session:
                    log = session.query(TaskLog).filter(TaskLog.id == task_log_id).first()
                    if log:
                        log.error_type = error_type
                        log.message = message_content
                        option_json = log.option_json or {}
                        option_json["traceback"] = tb_message
                        log.option_json = option_json

                logger.error(f"Task '{_task_name}' failed: {error_type}")

                # エラーコールバック
                if on_error:
                    on_error(
                        task_name=_task_name,
                        error_type=error_type,
                        error_message=str(e),
                        tb_message=tb_message,
                    )

            finally:
                # 標準出力/エラーを元に戻す
                if enable_message_logging:
                    sys.stdout = original_stdout
                    sys.stderr = original_stderr

                # is_running を False に更新
                with _db_manager.get_sync_transaction() as session:
                    log = session.query(TaskLog).filter(TaskLog.id == task_log_id).first()
                    if log:
                        log.is_running = False

                # クリーンアップコールバック
                if on_cleanup:
                    on_cleanup(task_log_id, _task_name)

            # 完了コールバック
            if on_done and not stored_exception:
                on_done(task_log_id, _task_name)

            # 例外があれば再発生
            if stored_exception:
                raise stored_exception

            return result

        return wrapper

    return decorator
