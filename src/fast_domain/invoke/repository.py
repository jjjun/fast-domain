"""Task logging repository."""
import os
from datetime import datetime
from typing import List, Optional

from pydantic import Field
from repom import BaseRepository
from repom.custom_types.ListJSON import listjson_filter
from sqlalchemy import and_, delete, or_

from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.repom import FilterParams


class TaskLogFilterParams(FilterParams):
    """TaskLog フィルタパラメータ

    FastAPI の Query パラメータとして使用し、クライアント側に型情報を提供
    list_endpoint デコレータが自動的にフィルタリングに使用
    """

    task_name: Optional[str] = Field(
        None, max_length=256, description="タスク名で部分一致フィルタ"
    )

    status: Optional[str] = Field(None, description="ステータスでフィルタ（queued/running/success/error）")

    error_only: Optional[bool] = Field(
        None, description="エラーがあるログのみを取得（True の場合）"
    )

    created_at_from: Optional[datetime] = Field(
        None,
        description="Include task logs with created_at greater than or equal to this date-time.",
    )
    created_at_to: Optional[datetime] = Field(
        None,
        description="Include task logs with created_at less than this date-time.",
    )

    exclude_task_names: Optional[List[str]] = Field(
        default=[], description="除外するタスク名のリスト"
    )
    exclude_task_name_patterns: Optional[List[str]] = Field(
        default=[],
        description=(
            "Exclude task names by whole-name wildcard patterns. "
            "'*' matches zero or more characters."
        ),
    )


class TaskLogRepository(BaseRepository[TaskLog]):
    """TaskLog リポジトリ

    Pattern B: model を明示的に指定
    BaseRepository の標準メソッド (find, find_one, count など) を使用
    """

    default_order_by = "id:desc"

    def __init__(self, session):
        super().__init__(TaskLog, session)

    def create_task_log(
        self,
        task_name: str,
        *,
        status: str = TaskStatus.running.value,
        resource_keys: list[str] | None = None,
    ) -> TaskLog:
        """新しい TaskLog を作成して flush まで実行

        Args:
            task_name: タスク名
            status: 初期ステータス（デフォルト: running）

        Returns:
            TaskLog: 作成された TaskLog インスタンス（ID 付き）

        Note:
            commit は呼び出し側の transaction context で行われる
        """
        task_log = TaskLog(
            task_name=task_name,
            status=status,
            error_type="",
            message="",
            resource_keys=resource_keys or [],
            pid=os.getpid(),
        )
        return self.save(task_log)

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

    def get_active_by_resource_key(self, resource_key: str) -> list[TaskLog]:
        return (
            self.session.query(TaskLog)
            .filter(
                TaskLog.status.in_([TaskStatus.queued.value, TaskStatus.running.value]),
                *listjson_filter(TaskLog.resource_keys, [resource_key]),
            )
            .order_by(TaskLog.id.desc())
            .all()
        )

    def purge_older_than(
        self,
        cutoff: datetime,
        *,
        include_running: bool = False,
    ) -> int:
        """Delete TaskLog records older than cutoff.

        Args:
            cutoff: Delete rows where created_at is older than this timestamp
            include_running: When True, also delete rows marked as running

        Returns:
            int: Number of deleted rows
        """
        stmt = delete(TaskLog).where(TaskLog.created_at < cutoff)
        if not include_running:
            stmt = stmt.where(
                self.model.status.notin_(
                    [TaskStatus.queued.value, TaskStatus.running.value]
                )
            )

        result = self.session.execute(stmt)
        return int(result.rowcount or 0)

    def _build_filters(self, params: Optional[TaskLogFilterParams]) -> list:
        """FilterParams から SQLAlchemy フィルタを構築

        repom の推奨パターン: 複雑な条件の場合は _build_filters() をオーバーライド
        """
        if not params:
            return []

        filters = []

        # エラーのみフィルタ（error_type が NULL でも空文字でもない）
        # NOTE: has_error (models.TaskLog.to_dict) はキャンセルマーカー付きの
        # 行を除外するが、このクエリフィルタは意図的にそれより広いまま。
        # error_only=true で運用者がキャンセルも含めて拾えるようにするため。
        if params.error_only is not None and params.error_only:
            filters.append(
                or_(
                    and_(
                        self.model.error_type.isnot(None),
                        self.model.error_type != "",
                    ),
                    self.model.status == TaskStatus.error.value,
                )
            )

        # ステータスフィルタ
        if params.status is not None:
            filters.append(self.model.status == params.status)

        # タスク名の部分一致
        if params.task_name is not None:
            filters.append(
                self.model.task_name.contains(params.task_name, autoescape=True)
            )

        if params.created_at_from is not None:
            filters.append(self.model.created_at >= params.created_at_from)

        if params.created_at_to is not None:
            filters.append(self.model.created_at < params.created_at_to)

        # 除外するタスク名（NOT IN）
        if params.exclude_task_names:
            filters.append(~self.model.task_name.in_(params.exclude_task_names))

        if params.exclude_task_name_patterns:
            for pattern in params.exclude_task_name_patterns:
                filters.append(
                    ~self.model.task_name.like(
                        self._task_name_wildcard_to_like(pattern),
                        escape="\\",
                    )
                )

        return filters

    @staticmethod
    def _task_name_wildcard_to_like(pattern: str) -> str:
        escaped = (
            pattern.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        return escaped.replace("*", "%")
