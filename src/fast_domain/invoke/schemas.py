"""Task logging schemas for API."""
from typing import Optional, Any, Dict
from pydantic import BaseModel, Field, ConfigDict

from fast_domain.invoke.models import TaskLog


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

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "backup",
                "doc": "データベースのバックアップを実行する",
                "track": True,
                "api_enabled": True,
                "is_running": False,
            }
        }
    )


class TaskExecutionRequest(BaseModel):
    """タスク実行リクエスト

    API 経由でタスクを実行する際に使用するリクエストボディ。
    """

    parameters: Optional[Dict[str, Any]] = Field(
        default={},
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
    """タスク実行レスポンス

    タスク実行結果を返す際に使用します。
    """

    status: str = Field(
        ...,
        description="実行ステータス（'success' または 'error'）",
        pattern="^(success|error)$",
    )
    stdout: str = Field(default="", description="標準出力キャプチャ")
    stderr: str = Field(default="", description="標準エラーキャプチャ")
    error_type: str = Field(default="", description="エラータイプ")
    error_message: str = Field(default="", description="エラーメッセージ")
    task_log_id: Optional[int] = Field(
        None,
        description="TaskLog ID（track=True の場合のみ設定）",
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
