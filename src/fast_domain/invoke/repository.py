"""Task logging repository."""
from typing import List, Optional

from repom import BaseRepository

from fast_domain.invoke.models import TaskLog


class TaskLogRepository(BaseRepository[TaskLog]):
    """TaskLog リポジトリ

    Pattern B: model を明示的に指定
    """

    def __init__(self, session):
        super().__init__(TaskLog, session)

    def find_by_task_name(self, task_name: str, limit: int = 100) -> List[TaskLog]:
        """特定タスク名のログを取得"""
        return self.find(
            filters=[TaskLog.task_name == task_name],
            order_by=TaskLog.id.desc(),  # リストではなく単一の式
            limit=limit,
        )

    def find_latest_by_task_name(self, task_name: str) -> Optional[TaskLog]:
        """特定タスク名の最新ログを取得"""
        return self.find_one(
            filters=[TaskLog.task_name == task_name],
            order_by=TaskLog.id.desc()  # リストではなく単一の式
        )

    def find_running_tasks(self) -> List[TaskLog]:
        """実行中のタスクを取得"""
        return self.find(filters=[TaskLog.is_running == True])

    def find_error_logs(self, limit: int = 100) -> List[TaskLog]:
        """エラーログのみ取得"""
        return self.find(
            filters=[TaskLog.error_type != ""],
            order_by=TaskLog.id.desc(),  # リストではなく単一の式
            limit=limit,
        )
