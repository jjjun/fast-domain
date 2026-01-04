"""Task logging schemas for API."""
from typing import Optional

from pydantic import BaseModel, Field


class TaskLogFilterParams(BaseModel):
    """TaskLog フィルタパラメータ

    list_endpoint デコレータが自動的にフィルタリングに使用
    """

    task_name: Optional[str] = Field(None, description="タスク名でフィルタ")

    is_running: Optional[bool] = Field(None, description="実行中フラグでフィルタ")

    error_type: Optional[str] = Field(
        None, description="エラータイプでフィルタ（空文字列ならエラーなし）"
    )

    # has_error は計算フィールドなので、カスタム処理が必要
    # → カスタムエンドポイント /logs/errors を使用
