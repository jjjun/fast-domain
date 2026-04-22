"""Invoke タスク実行ログモデル"""

from datetime import datetime
from enum import Enum
from typing import Optional

from repom import BaseModelAuto
from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON


class TaskStatus(str, Enum):
    """タスク実行ステータス

    OpenAPI スキーマにも列挙値として公開される。
    """

    queued = "queued"
    running = "running"
    success = "success"
    error = "error"


class TaskLog(BaseModelAuto, use_created_at=True):
    """Invoke タスク実行ログモデル

    タスクの実行状態を記録し、重複実行を防止します。

    Attributes:
        task_name: タスク名（例: "db.migrate", "dev.test"）
        status: 実行ステータス（queued / running / success / error）
        error_type: エラータイプ（エラーがない場合は空文字）
        message: 実行ログメッセージ（標準出力キャプチャ）
        option_json: オプション情報（JSON形式）
        pid: プロセスID
        arq_job_id: arq ジョブID（非同期実行時のみ設定）
        started_at: 実行開始日時
        finished_at: 実行完了日時
        created_at: 作成日時（自動設定）
    """

    __tablename__ = "task_logs"

    task_name: Mapped[str] = mapped_column(
        String(255), nullable=False, info={"description": "タスク名"}
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=TaskStatus.queued.value,
        info={"description": "実行ステータス"},
    )
    error_type: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", info={"description": "エラータイプ"}
    )
    message: Mapped[str] = mapped_column(
        Text, nullable=False, default="", info={"description": "実行ログメッセージ"}
    )
    option_json: Mapped[Optional[dict]] = mapped_column(
        JSON, info={"description": "オプション情報（JSON）"}
    )
    pid: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, info={"description": "プロセスID"}
    )
    arq_job_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, default=None, info={"description": "arq ジョブID"}
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True, default=None, info={"description": "実行開始日時"}
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True, default=None, info={"description": "実行完了日時"}
    )

    @property
    def is_running(self) -> bool:
        """後方互換: status == running かどうかを返す"""
        return self.status == TaskStatus.running.value

    @BaseModelAuto.response_field(has_error=bool, is_running=bool)
    def to_dict(self):
        """辞書形式に変換（has_error, is_running フィールドを追加）"""
        data = super().to_dict()
        data.update(
            {
                "has_error": bool(self.error_type),
                "is_running": self.is_running,
            }
        )
        return data
