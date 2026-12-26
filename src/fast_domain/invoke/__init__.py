"""
Invoke タスクランナー統合

このモジュールは invoke (pyinvoke.org) との統合を提供します。

Usage:
    # カスタム @task デコレータ（TaskLog保存制御付き）
    from fast_domain.invoke import task

    @task(track=False)
    def info(c):
        '''CLI 実行では TaskLog を記録しない（既定）'''
        pass

    # その他のコンポーネント
    from fast_domain.invoke.models import TaskLog
    from fast_domain.invoke.executor import TrackedExecutor
    from fast_domain.invoke.loader import load_tasks_from_config
    from fast_domain.invoke.config import TaskConfig
    from fast_domain.invoke.repository import TaskLogRepository
    from fast_domain.invoke.schemas import TaskLogResponse
"""

# カスタム task デコレータをエクスポート
# Invoke subprocesses can query TaskLog before app startup model loading runs.
# Ensure relationship("User") targets are registered before TaskLog is imported.
from fast_domain.optional_dependencies import extra_is_available

if extra_is_available("auth"):
    from fast_domain.auth import models as _auth_models  # noqa: F401

from .decorators import task
from .models import TaskStatus
from .remote_resources import RemoteResourceOwnershipService

__all__ = ["task", "TaskStatus", "RemoteResourceOwnershipService"]
