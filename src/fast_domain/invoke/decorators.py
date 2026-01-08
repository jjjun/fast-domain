"""Invoke タスク追跡デコレータ（非推奨 - executor.py を使用してください）

このモジュールは後方互換性のために残されていますが、新しいコードでは使用しないでください。
代わりに TrackedExecutor を使用してください。
"""
from fast_domain.invoke.executor import TaskAlreadyRunningError
import logging

logger = logging.getLogger(__name__)

# 後方互換性のために TaskAlreadyRunningError を再エクスポート

__all__ = ["TaskAlreadyRunningError"]
