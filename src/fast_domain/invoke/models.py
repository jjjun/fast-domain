"""Invoke タスク実行ログモデル"""

from typing import Optional

from repom.base_model_auto import BaseModelAuto
from sqlalchemy import Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON


class TaskLog(BaseModelAuto, use_created_at=True):
    """Invoke タスク実行ログモデル

    タスクの実行状態を記録し、重複実行を防止します。

    Attributes:
        task_name: タスク名（例: "db.migrate", "dev.test"）
        error_type: エラータイプ（エラーがない場合は空文字）
        message: 実行ログメッセージ（標準出力キャプチャ）
        option_json: オプション情報（JSON形式）
        is_running: 実行中フラグ
        pid: プロセスID
        created_at: 作成日時（自動設定）
    """

    __tablename__ = "task_logs"

    task_name: Mapped[str] = mapped_column(
        String(255), nullable=False, info={"description": "タスク名"}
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
    is_running: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, info={"description": "実行中フラグ"}
    )
    pid: Mapped[int] = mapped_column(
        Integer, nullable=False, info={"description": "プロセスID"}
    )

    @BaseModelAuto.response_field(has_error=bool)
    def to_dict(self):
        """辞書形式に変換（has_error フィールドを追加）"""
        data = super().to_dict()
        data.update(
            {
                "has_error": bool(self.error_type),
            }
        )
        return data
