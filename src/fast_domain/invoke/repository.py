"""Task logging repository."""
import os
from datetime import datetime
from typing import Annotated, List, Optional

import psutil
from pydantic import Field, field_validator
from repom import BaseRepository, gte_column, lt_column
from repom.custom_types.ListJSON import listjson_filter
from sqlalchemy import and_, or_

from fast_domain.invoke.models import PID_CREATE_TIME_OPTION_KEY, TaskLog, TaskStatus
from fast_domain.repom import FilterParams

_MAX_TASK_NAME_FILTER_LENGTH = 256
_MAX_TASK_NAME_PATTERN_WILDCARDS = 8

TaskNameFilterValue = Annotated[str, Field(max_length=_MAX_TASK_NAME_FILTER_LENGTH)]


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

    exclude_task_names: Optional[List[TaskNameFilterValue]] = Field(
        default=[],
        max_length=100,
        description="除外するタスク名のリスト",
    )
    exclude_task_name_patterns: Optional[List[TaskNameFilterValue]] = Field(
        default=[],
        max_length=100,
        description=(
            "Exclude task names by whole-name wildcard patterns. "
            "'*' matches zero or more characters. At most 100 values, each at most "
            f"{_MAX_TASK_NAME_FILTER_LENGTH} characters and {_MAX_TASK_NAME_PATTERN_WILDCARDS} wildcards."
        ),
    )

    @field_validator("exclude_task_name_patterns")
    @classmethod
    def validate_task_name_pattern_wildcards(cls, patterns):
        if patterns is not None and any(
            pattern.count("*") > _MAX_TASK_NAME_PATTERN_WILDCARDS
            for pattern in patterns
        ):
            raise ValueError(
                "each task name pattern accepts at most "
                f"{_MAX_TASK_NAME_PATTERN_WILDCARDS} '*' wildcards"
            )
        return patterns


class TaskLogRepository(BaseRepository[TaskLog]):
    """TaskLog リポジトリ

    Pattern B: model を明示的に指定
    BaseRepository の標準メソッド (find, find_one, count など) を使用
    """

    default_order_by = "id:desc"
    field_to_column = {
        "created_at_from": gte_column(TaskLog.created_at),
        "created_at_to": lt_column(TaskLog.created_at),
    }

    def __init__(self, session):
        super().__init__(TaskLog, session)

    def create_task_log(
        self,
        task_name: str,
        *,
        status: str = TaskStatus.running.value,
        resource_keys: list[str] | None = None,
        option_json: dict | None = None,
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
        pid = os.getpid()
        task_option_json = dict(option_json) if option_json is not None else None
        try:
            pid_create_time = psutil.Process(pid).create_time()
        except (psutil.Error, ProcessLookupError):
            pid_create_time = None
        if pid_create_time is not None:
            if task_option_json is None:
                task_option_json = {}
            task_option_json[PID_CREATE_TIME_OPTION_KEY] = pid_create_time

        task_log = TaskLog(
            task_name=task_name,
            status=status,
            error_type="",
            message="",
            option_json=task_option_json,
            resource_keys=resource_keys or [],
            pid=pid,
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
        filters = [TaskLog.created_at < cutoff]
        if not include_running:
            filters.append(
                self.model.status.notin_(
                    [TaskStatus.queued.value, TaskStatus.running.value]
                )
            )
        return self.bulk_delete(filters=filters)

    def _build_filters(self, params: Optional[TaskLogFilterParams]) -> list:
        """FilterParams から SQLAlchemy フィルタを構築

        repom の推奨パターン: 複雑な条件の場合は _build_filters() をオーバーライド
        """
        if params is None:
            return []

        filters = super()._build_filters(params)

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
