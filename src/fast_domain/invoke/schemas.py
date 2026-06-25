"""Task logging schemas for API."""
from typing import Any, Dict, Optional

from pydantic import BaseModel, ConfigDict, Field

from fast_domain.invoke.models import TaskLog, TaskStatus

# Response スキーマを自動生成
TaskLogResponse = TaskLog.get_response_schema()


class TaskMetadataResponse(BaseModel):
    """invoke タスクのメタデータ（API レスポンス）

    API 経由で実行可能なタスクの情報を返す際に使用します。
    """

    name: str = Field(..., description="タスク名（例: 'backup'、'repom.migrate'）")
    doc: Optional[str] = Field(None, description="タスクの説明（docstring）")
    track: bool = Field(False, description="DB 追跡が有効か")
    api_enabled: bool = Field(False, description="API 経由実行が許可されているか")
    is_running: bool = Field(False, description="現在実行中かどうか")

    arq_cron: Optional[Dict[str, Any]] = Field(
        None,
        description="Read-only arq cron schedule metadata declared on the task.",
    )
    arq_random: Optional[Dict[str, Any]] = Field(
        None,
        description="Read-only arq random-window schedule metadata declared on the task.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "backup",
                "doc": "データベースのバックアップを実行する",
                "track": True,
                "api_enabled": True,
                "is_running": False,
                "arq_cron": {"hour": 3, "minute": 0},
                "arq_random": None,
            }
        }
    )


class TaskExecutionRequest(BaseModel):
    """タスク実行リクエスト

    API 経由でタスクを実行する際に使用するリクエストボディ。
    """

    parameters: Optional[Dict[str, Any]] = Field(
        default_factory=dict,
        description="タスクに渡すパラメータ（キーと値のペア）",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "parameters": {
                    "backup_type": "full",
                    "destination": "/backups",
                }
            }
        }
    )


class TaskExecutionResponse(BaseModel):
    """タスク実行レスポンス（同期モード）

    タスク実行結果を返す際に使用します。
    """

    status: TaskStatus = Field(
        ...,
        description="実行ステータス",
    )
    stdout: str = Field(default="", description="標準出力キャプチャ")
    stderr: str = Field(default="", description="標準エラーキャプチャ")
    error_type: str = Field(default="", description="エラータイプ")
    error_message: str = Field(default="", description="エラーメッセージ")
    task_log_id: Optional[int] = Field(
        None,
        description="TaskLog ID（TaskLog 記録時に設定）",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "status": "success",
                "stdout": "Backup completed in 3.45 seconds...",
                "stderr": "",
                "error_type": "",
                "error_message": "",
                "task_log_id": 42,
            }
        }
    )


class TaskEnqueueResponse(BaseModel):
    """タスク実行レスポンス（非同期モード）

    タスクを arq ワーカーに enqueue した結果を返す際に使用します。
    """

    status: TaskStatus = Field(
        ...,
        description="実行ステータス（queued）",
    )
    task_log_id: int = Field(
        ...,
        description="TaskLog ID（ポーリング用）",
    )
    arq_job_id: str = Field(
        ...,
        description="arq ジョブ ID",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "status": "queued",
                "task_log_id": 456,
                "arq_job_id": "abc-123-def",
            }
        }
    )
