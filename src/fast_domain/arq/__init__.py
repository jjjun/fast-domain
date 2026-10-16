"""Arq Redis pool integration for fast-domain.

Arq (Redis-based job queue) integration with automatic lifecycle management.

Features:
    - Optional Redis bootstrap before Arq pool initialization
    - Automatic Redis pool initialization on FastAPI startup
    - Automatic Redis pool cleanup on FastAPI shutdown
    - Simple API for enqueueing jobs
    - Configuration-based enabling (`config.arq.enable`)

Configuration:
    - `config.arq.enable`: enable Arq integration
    - `config.arq.redis_docker_auto_start`: auto-start Redis on app startup
    - `config.arq.redis_docker_start_timeout`: Redis readiness wait in seconds

    Redis 接続情報 (host / port / database) は :mod:`repom.config.config.redis`
    が唯一の真実。 arq とその他のコンポーネントはここを共有して参照する
    (issue #134)。

Note:
    - When `config.arq.enable = True`, fast-domain auto-registers
      `redis_bootstrap_lifespan -> arq_lifespan`
    - Redis pool is shared across the application
    - Jobs are queued in Redis, not in the database
"""

from fast_domain.arq.dependencies import close_redis_pool, get_redis_pool
from fast_domain.arq.lifespan import arq_lifespan
from fast_domain.arq.worker_log import (
    InvokeJobKind,
    InvokeJobRef,
    InvokeJobRefResolver,
    WorkerLifecycle,
    WorkerLogEvent,
    WorkerTaskCounts,
    parse_worker_log_line,
    summarize_worker_lifecycle,
)

__all__ = [
    "get_redis_pool",
    "close_redis_pool",
    "arq_lifespan",
    "InvokeJobKind",
    "InvokeJobRef",
    "InvokeJobRefResolver",
    "WorkerLifecycle",
    "WorkerLogEvent",
    "WorkerTaskCounts",
    "parse_worker_log_line",
    "summarize_worker_lifecycle",
]
