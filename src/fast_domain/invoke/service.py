"""Invoke タスク一覧取得・実行サービス

API 経由で実行可能なタスクの一覧取得、メタデータ抽出、実行機能を提供します。
"""

from __future__ import annotations

import io
import inspect
import traceback
from dataclasses import dataclass
from typing import Optional, List, Dict, Any

from invoke import Task, Context, Config

from fast_domain.invoke.loader import load_tasks_from_config
from fast_domain.logging import get_logger

logger = get_logger(__name__)


# ==========================================
# カスタム例外
# ==========================================


class TaskNotFoundError(Exception):
    """タスクが見つからない場合に発生する例外"""
    pass


class TaskNotApiEnabledError(Exception):
    """タスクが API 実行未対応（api_enabled=False）の場合に発生する例外"""
    pass


# ==========================================
# データクラス
# ==========================================


@dataclass
class TaskMetadata:
    """invoke タスクのメタデータ

    Attributes:
        name: タスク名（例: "backup"、"repom.migrate"）
        doc: タスクの説明（docstring）
        track: DB 追跡が有効か（should_track 属性）
        api_enabled: API 経由実行が許可されているか（api_enabled 属性）
    """

    name: str
    doc: Optional[str] = None
    track: bool = False
    api_enabled: bool = False

    def to_dict(self) -> dict:
        """辞書形式に変換"""
        return {
            "name": self.name,
            "doc": self.doc,
            "track": self.track,
            "api_enabled": self.api_enabled,
        }


def _normalize_task_doc(task_obj: Task) -> Optional[str]:
    """Return a string description for API responses.

    invoke.Task.help may contain per-parameter help as a dict, which cannot be
    returned directly through the response schema.
    """
    help_value = getattr(task_obj, "help", None)

    if isinstance(help_value, str):
        return help_value or None

    body = getattr(task_obj, "body", None)
    docstring = inspect.getdoc(body) if body is not None else None
    if docstring:
        return docstring

    if isinstance(help_value, dict):
        help_lines = [
            f"{key}: {value}"
            for key, value in help_value.items()
            if isinstance(key, str) and isinstance(value, str)
        ]
        return "\n".join(help_lines) or None

    if help_value is None:
        return None

    return str(help_value)


@dataclass
class TaskExecutionResult:
    """タスク実行結果

    Attributes:
        status: 実行ステータス（'success' または 'error'）
        stdout: 標準出力キャプチャ
        stderr: 標準エラーキャプチャ
        error_type: エラータイプ（エラーがない場合は空文字）
        error_message: エラーメッセージ（エラーがない場合は空文字）
        task_log_id: TaskLog ID（track=True の場合のみ設定）
    """

    status: str  # 'success' or 'error'
    stdout: str = ""
    stderr: str = ""
    error_type: str = ""
    error_message: str = ""
    task_log_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        """辞書形式に変換"""
        return {
            "status": self.status,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "task_log_id": self.task_log_id,
        }


def get_api_enabled_tasks() -> List[TaskMetadata]:
    """API 経由で実行可能なタスク一覧を取得

    load_tasks_from_config() で読み込まれたタスクを走査し、
    api_enabled=True のタスクのみを抽出します。

    Returns:
        TaskMetadata のリスト（api_enabled=True のタスクのみ）

    Note:
        Task オブジェクトの api_enabled 属性がない場合は False と見なします。
    """
    try:
        # ローダーでタスクを読み込み
        result = load_tasks_from_config()

        # invoke.Program の場合は namespace を取得
        from invoke import Program
        collection = result.namespace if isinstance(result, Program) else result

        tasks_metadata: List[TaskMetadata] = []

        # コレクション内のすべてのタスクを再帰的に走査
        _extract_api_tasks_from_collection(collection, "", tasks_metadata)

        logger.info(f"Found {len(tasks_metadata)} API-enabled task(s)")
        return tasks_metadata

    except Exception as e:
        logger.error(f"Failed to get API-enabled tasks: {e}", exc_info=True)
        return []


def _extract_api_tasks_from_collection(
    collection: object, prefix: str, result: List[TaskMetadata]
) -> None:
    """コレクション内のタスクを再帰的に抽出

    invoke.Collection のネストされた構造を走査し、
    api_enabled=True のタスクを result に追加します。

    Args:
        collection: invoke.Collection オブジェクト
        prefix: 現在の名前空間プレフィックス（例: "repom"）
        result: 抽出結果を格納するリスト
    """
    from invoke import Collection, Task

    if not isinstance(collection, Collection):
        return

    # 現在のレベルのタスクを抽出
    for task_name, task_obj in collection.tasks.items():
        if isinstance(task_obj, Task):
            # api_enabled 属性をチェック（デフォルト: False）
            api_enabled = getattr(task_obj, "api_enabled", False)

            if api_enabled:
                # 完全修飾タスク名を構築
                full_name = f"{prefix}.{task_name}" if prefix else task_name

                # メタデータを抽出
                doc = _normalize_task_doc(task_obj)
                track = getattr(task_obj, "should_track", False)

                metadata = TaskMetadata(
                    name=full_name,
                    doc=doc,
                    track=track,
                    api_enabled=api_enabled,
                )

                result.append(metadata)

    # サブコレクション（ネストされた namespace）を再帰的に処理
    for namespace_name, sub_collection in collection.collections.items():
        new_prefix = f"{prefix}.{namespace_name}" if prefix else namespace_name
        _extract_api_tasks_from_collection(sub_collection, new_prefix, result)


def get_task_by_name(task_name: str) -> Optional[Task]:
    """タスク名からタスクオブジェクトを取得

    ネストされたコレクションを走査してタスクを検索します。

    Args:
        task_name: タスク名（例: "repom.backup"）

    Returns:
        Task オブジェクト、見つからない場合は None
    """
    try:
        result = load_tasks_from_config()

        from invoke import Program
        collection = result.namespace if isinstance(result, Program) else result

        # ネストされた構造に対応：task_name を "." で分割
        parts = task_name.split(".")

        current = collection
        for part in parts:
            if isinstance(current, object) and hasattr(current, "collections"):
                # サブコレクションを取得
                if part in current.collections:
                    current = current.collections[part]
                    continue

            if isinstance(current, object) and hasattr(current, "tasks"):
                # タスクを取得
                if part in current.tasks:
                    task_obj = current.tasks[part]
                    from invoke import Task
                    if isinstance(task_obj, Task):
                        return task_obj

            return None

        # 最終的な current がタスクか確認
        from invoke import Task
        if isinstance(current, Task):
            return current

        return None

    except Exception as e:
        logger.error(f"Failed to get task '{task_name}': {e}")
        return None


def _get_task_tracking_settings() -> Dict[str, bool]:
    """Task tracking related settings for API execution."""
    from fast_domain.config import config

    return {
        "enable_tracking": bool(getattr(config.tasks, "enable_tracking", True)),
        "enable_message_logging": bool(
            getattr(config.tasks, "enable_message_logging", True)
        ),
        "check_duplicate": bool(getattr(config.tasks, "check_duplicate", True)),
        "block_without_psutil": bool(
            getattr(config.tasks, "block_without_psutil", True)
        ),
    }


def _get_db_session():
    from repom.database import _db_manager

    return _db_manager.get_sync_transaction()


def _create_api_task_log(task_name: str, settings: Dict[str, bool]) -> int:
    """Create TaskLog for API task execution and return created log id."""
    from fast_domain.invoke.repository import TaskLogRepository

    with _get_db_session() as session:
        repo = TaskLogRepository(session=session)

        if settings["check_duplicate"]:
            previous = repo.get_latest_by_task_name(task_name)
            if previous and previous.is_running:
                try:
                    import psutil
                except ImportError:
                    psutil = None

                if psutil is not None:
                    try:
                        process = psutil.Process(previous.pid)
                        if process.is_running():
                            raise RuntimeError(
                                f"Task '{task_name}' is already running (PID: {previous.pid})"
                            )
                    except (psutil.NoSuchProcess, ProcessLookupError):
                        previous.is_running = False
                elif settings["block_without_psutil"]:
                    raise RuntimeError(
                        "psutil not installed. Cannot verify duplicated running task."
                    )
                else:
                    logger.warning(
                        "psutil not installed. Duplicate task check is skipped for API execution."
                    )

        return repo.create_task_log(task_name).id


def _update_api_task_log_success(
    task_log_id: int,
    message: str,
    settings: Dict[str, bool],
) -> None:
    """Update TaskLog on successful API execution."""
    if not settings["enable_message_logging"]:
        return

    from fast_domain.invoke.repository import TaskLogRepository

    with _get_db_session() as session:
        repo = TaskLogRepository(session=session)
        log = repo.get_by_id(task_log_id)
        if log:
            log.message = message


def _update_api_task_log_error(
    task_log_id: int,
    exception: Exception,
    message: str,
    settings: Dict[str, bool],
) -> None:
    """Update TaskLog on failed API execution."""
    from fast_domain.invoke.repository import TaskLogRepository

    message_content = message if settings["enable_message_logging"] else ""

    with _get_db_session() as session:
        repo = TaskLogRepository(session=session)
        log = repo.get_by_id(task_log_id)
        if log:
            log.error_type = type(exception).__name__
            log.message = message_content
            option_json = log.option_json or {}
            option_json["traceback"] = traceback.format_exc()
            log.option_json = option_json


def _finalize_api_task_log(task_log_id: int) -> None:
    """Set TaskLog.is_running=False for API execution path."""
    from fast_domain.invoke.repository import TaskLogRepository

    with _get_db_session() as session:
        repo = TaskLogRepository(session=session)
        log = repo.get_by_id(task_log_id)
        if log:
            log.is_running = False


def execute_invoke_task(task_name: str, **kwargs) -> TaskExecutionResult:
    """API 経由でタスクを実行

    指定されたタスク名に対応するタスクを Collection から取得し、
    api_enabled=True の場合にのみ実行します。

    Args:
        task_name: タスク名（例: "backup"、"repom.migrate"）
        **kwargs: タスクに渡すパラメータ（invoke の Context から自動構築）

    Returns:
        TaskExecutionResult: 実行結果

    Raises:
        TaskNotFoundError: タスクが見つからない場合
        TaskNotApiEnabledError: タスクが API 実行未対応の場合
    """
    stdout_capture = io.StringIO()
    stderr_capture = io.StringIO()
    task_log_id: Optional[int] = None
    should_track = False
    tracking_settings = _get_task_tracking_settings()

    try:
        # タスク取得
        task = get_task_by_name(task_name)
        if task is None:
            raise TaskNotFoundError(f"Task '{task_name}' not found")

        # api_enabled チェック
        api_enabled = getattr(task, "api_enabled", False)
        if not api_enabled:
            raise TaskNotApiEnabledError(
                f"Task '{task_name}' is not API-enabled (api_enabled=False)"
            )

        # API 経由は常に TaskLog を作成（セキュリティ・監査目的）
        # track 属性は CLI のみに影響し、API では無視される
        # ただし、グローバル設定 enable_tracking=False の場合は作成しない
        should_track = bool(tracking_settings["enable_tracking"])

        if should_track:
            task_log_id = _create_api_task_log(task_name, tracking_settings)

        # Config を作成（シンプルなConfig）
        config = Config()

        # Context を構築
        try:
            context = Context(config=config, **kwargs)
        except TypeError:
            # kwargs に不正なパラメータがある場合は、空でコンテキスト作成
            context = Context(config=config)

        # stdout/stderr をリダイレクト
        import sys

        old_stdout = sys.stdout
        old_stderr = sys.stderr
        try:
            sys.stdout = stdout_capture
            sys.stderr = stderr_capture

            # タスク実行
            task.body(context)

        finally:
            sys.stdout = old_stdout
            sys.stderr = old_stderr

        if should_track and task_log_id is not None:
            _update_api_task_log_success(
                task_log_id,
                stdout_capture.getvalue() + stderr_capture.getvalue(),
                tracking_settings,
            )

        # 実行結果を構築
        return TaskExecutionResult(
            status="success",
            stdout=stdout_capture.getvalue(),
            stderr=stderr_capture.getvalue(),
            error_type="",
            error_message="",
            task_log_id=task_log_id,
        )

    except TaskNotFoundError as e:
        logger.error(f"Task not found: {e}")
        raise

    except TaskNotApiEnabledError as e:
        logger.error(f"Task not API-enabled: {e}")
        raise

    except Exception as e:
        logger.error(f"Task execution failed: {e}", exc_info=True)

        if should_track and task_log_id is not None:
            try:
                _update_api_task_log_error(
                    task_log_id,
                    e,
                    stdout_capture.getvalue() + stderr_capture.getvalue(),
                    tracking_settings,
                )
            except Exception as update_error:
                logger.warning(
                    f"Failed to update TaskLog(id={task_log_id}) on error: {update_error}"
                )

        return TaskExecutionResult(
            status="error",
            stdout=stdout_capture.getvalue(),
            stderr=stderr_capture.getvalue(),
            error_type=type(e).__name__,
            error_message=str(e),
            task_log_id=task_log_id,
        )

    finally:
        if should_track and task_log_id is not None:
            try:
                _finalize_api_task_log(task_log_id)
            except Exception as finalize_error:
                logger.warning(
                    f"Failed to finalize TaskLog(id={task_log_id}): {finalize_error}"
                )
