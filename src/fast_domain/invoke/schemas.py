"""Task logging schemas for API."""
from datetime import datetime
from typing import Any, Dict, Optional

from pydantic import BaseModel, ConfigDict, Field

from fast_domain.invoke.models import TaskLog, TaskStatus

# Response スキーマを自動生成
TaskLogResponse = TaskLog.get_response_schema()


class TaskParameterMetadataResponse(BaseModel):
    """Read-only invoke task parameter metadata exposed by GET /tasks."""

    api_name: str = Field(
        ...,
        description="JSON key accepted inside TaskExecutionRequest.parameters.",
    )
    cli_names: list[str] = Field(
        default_factory=list,
        description="Invoke CLI flag names for display only.",
    )
    kind: str = Field(
        "str",
        description="Coarse display type derived from invoke argument metadata.",
    )
    required: bool = Field(
        False,
        description="True when the task function parameter has no default.",
    )
    default: Any = Field(
        None,
        description="JSON-safe default value when representable.",
    )
    help: Optional[str] = Field(
        None,
        description="Per-parameter help text when declared on the invoke task.",
    )
    positional: bool = Field(
        False,
        description="Whether invoke treats the parameter as positional for CLI.",
    )
    value_optional: bool = Field(
        False,
        description="Whether invoke treats the flag value as optional.",
    )
    iterable: bool = Field(
        False,
        description="Whether invoke treats the value as list-like.",
    )
    incrementable: bool = Field(
        False,
        description="Whether invoke treats the flag as incrementable.",
    )


class TaskMetadataResponse(BaseModel):
    """invoke タスクのメタデータ（API レスポンス）

    API 経由で実行可能なタスクの情報を返す際に使用します。
    """

    name: str = Field(..., description="タスク名（例: 'backup'、'repom.migrate'）")
    doc: Optional[str] = Field(None, description="タスクの説明（docstring）")
    track: bool = Field(False, description="DB 追跡が有効か")
    api_enabled: bool = Field(False, description="API 経由実行が許可されているか")
    is_running: bool = Field(False, description="現在実行中かどうか")

    parameters: list[TaskParameterMetadataResponse] = Field(
        default_factory=list,
        description="Read-only invoke task parameter metadata for API execution.",
    )

    arq_cron: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "Read-only arq cron schedule metadata declared on the task. "
            "May include visible scheduled parameters; do not store secrets."
        ),
    )
    arq_random: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "Read-only arq random-window schedule metadata declared on the task. "
            "May include visible scheduled parameters; do not store secrets."
        ),
    )
    expected_outcome: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "Optional task metadata describing healthy result or timing "
            "expectations for health rollups."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "backup",
                "doc": "データベースのバックアップを実行する",
                "track": True,
                "api_enabled": True,
                "is_running": False,
                "parameters": [
                    {
                        "api_name": "display_name",
                        "cli_names": ["display-name", "d"],
                        "kind": "str",
                        "required": False,
                        "default": None,
                        "help": "Optional display name",
                        "positional": False,
                        "value_optional": False,
                        "iterable": False,
                        "incrementable": False,
                    }
                ],
                "arq_cron": {
                    "hour": 3,
                    "minute": 0,
                    "parameters": {"retention_days": 30},
                },
                "arq_random": None,
                "expected_outcome": {"max_duration_sec": 900},
            }
        }
    )


class TaskHealthResponse(BaseModel):
    """Compact per-task health rollup."""

    name: str = Field(..., description="Task name.")
    api_enabled: bool = Field(
        False,
        description="Whether the task is available through the invoke API.",
    )
    doc: Optional[str] = Field(None, description="Full task description.")
    short_description: Optional[str] = Field(
        None,
        description="First-line task description for compact triage views.",
    )
    arq_cron: Optional[Dict[str, Any]] = Field(
        None,
        description="Cron schedule metadata.",
    )
    arq_random: Optional[Dict[str, Any]] = Field(
        None,
        description="Random-window schedule metadata.",
    )
    expected_outcome: Optional[Dict[str, Any]] = Field(
        None,
        description="Optional healthy-outcome metadata used for anomaly checks.",
    )
    last_status: Optional[str] = Field(None, description="Most recent TaskLog status.")
    last_run_at: Optional[datetime] = Field(
        None,
        description="Most recent run timestamp.",
    )
    last_duration_sec: Optional[float] = Field(
        None,
        description="Most recent completed duration in seconds.",
    )
    last_log_id: Optional[int] = Field(None, description="Most recent TaskLog id.")
    runs: int = Field(0, description="Number of recent logs scanned for this task.")
    successes: int = Field(0, description="Recent successful run count.")
    errors: int = Field(0, description="Recent error run count.")
    error_rate: float = Field(0.0, description="Recent errors divided by runs.")
    last_error_type: Optional[str] = Field(None, description="Most recent error type.")
    avg_duration_sec: Optional[float] = Field(
        None,
        description="Average completed duration over the scanned window.",
    )
    max_duration_sec: Optional[float] = Field(
        None,
        description="Maximum completed duration over the scanned window.",
    )
    timeout_budget_sec: Optional[float] = Field(
        None,
        description="Detected timeout or duration budget in seconds.",
    )
    near_timeout: bool = Field(
        False,
        description="True when a recent run reached the task timeout boundary.",
    )
    has_anomaly: bool = Field(
        False,
        description="True when triage heuristics flagged the task.",
    )
    reason: str = Field("", description="Short semicolon-separated anomaly reason.")
    worst_log_id: Optional[int] = Field(
        None,
        description="TaskLog id to inspect first when an anomaly is present.",
    )


class TaskExecutionRequest(BaseModel):
    """タスク実行リクエスト

    API 経由でタスクを実行する際に使用するリクエストボディ。
    """

    parameters: Optional[Dict[str, Any]] = Field(
        default_factory=dict,
        description=(
            "JSON object of task parameters keyed by GET /tasks parameter "
            "api_name values. Values must match the exposed parameter kind "
            "and are passed through without type coercion."
        ),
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
