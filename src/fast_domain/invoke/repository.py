"""Task logging repository."""
import os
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

    exclude_task_names: Optional[List[str]] = Field(
        default=[], description="除外するタスク名のリスト"
    )


class TaskLogRepository(BaseRepository[TaskLog]):
    """TaskLog リポジトリ

    Pattern B: model を明示的に指定
    BaseRepository の標準メソッド (find, find_one, count など) を使用
    """

    def __init__(self, session):
        super().__init__(TaskLog, session)

    def create_task_log(self, task_name: str) -> TaskLog:
        """新しい TaskLog を作成して flush まで実行

        Args:
            task_name: タスク名

        Returns:
            TaskLog: 作成された TaskLog インスタンス（ID 付き）

        Note:
            commit は呼び出し側の transaction context で行われる
        """
        task_log = TaskLog(
            task_name=task_name,
            error_type="",
            message="",
            is_running=True,
            pid=os.getpid(),
        )
        self.session.add(task_log)
        self.session.flush()
        return task_log

    def get_latest_by_task_name(self, task_name: str) -> Optional[TaskLog]:
        """指定されたタスク名の最新 TaskLog を取得

        Args:
            task_name: タスク名

        Returns:
            Optional[TaskLog]: 最新の TaskLog、存在しない場合は None
        """
        filters = [TaskLog.task_name == task_name]
        return self.find_one(
            filters=filters,
            order_by=TaskLog.id.desc()
        )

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
