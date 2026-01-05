"""Task logging repository."""
from typing import Optional, List

from fastapi import Query
from pydantic import Field
from repom import BaseRepository
from repom.repositories import FilterParams
from sqlalchemy import and_

from fast_domain.invoke.models import TaskLog


class TaskLogFilterParams(FilterParams):
    """TaskLog フィルタパラメータ

    FastAPI の Query パラメータとして使用し、クライアント側に型情報を提供
    list_endpoint デコレータが自動的にフィルタリングに使用
    """

    task_name: Optional[str] = Field(None, description="タスク名で部分一致フィルタ")

    is_running: Optional[bool] = Field(None, description="実行中フラグでフィルタ")

    error_only: Optional[bool] = Field(
        None, description="エラーがあるログのみを取得（True の場合）"
    )

    exclude_task_names: List[str] = Field(
        default_factory=list, description="除外するタスク名のリスト"
    )


class TaskLogRepository(BaseRepository[TaskLog]):
    """TaskLog リポジトリ

    Pattern B: model を明示的に指定
    BaseRepository の標準メソッド (find, find_one, count など) を使用
    """

    def __init__(self, session):
        super().__init__(TaskLog, session)

    def _build_filters(self, params: Optional[TaskLogFilterParams]) -> list:
        """FilterParams から SQLAlchemy フィルタを構築

        repom の推奨パターン: 複雑な条件の場合は _build_filters() をオーバーライド
        """
        if not params:
            return []

        filters = []

        # エラーのみフィルタ（error_type が NULL でも空文字でもない）
        if params.error_only is not None and params.error_only:
            filters.append(
                and_(
                    self.model.error_type.isnot(None),
                    self.model.error_type != "",
                )
            )

        # 実行中フラグ
        if params.is_running is not None:
            filters.append(self.model.is_running == params.is_running)

        # タスク名の部分一致
        if params.task_name is not None:
            filters.append(self.model.task_name.contains(params.task_name))

        # 除外するタスク名（NOT IN）
        if params.exclude_task_names:
            filters.append(~self.model.task_name.in_(params.exclude_task_names))

        return filters
