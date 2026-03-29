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
    - `config.arq.redis_host`: Redis host
    - `config.arq.redis_port`: Redis port
    - `config.arq.redis_database`: Redis database
    - `config.arq.redis_docker_auto_start`: auto-start Redis on app startup
    - `config.arq.redis_docker_start_timeout`: Redis readiness wait in seconds

Note:
    - When `config.arq.enable = True`, fast-domain auto-registers
      `redis_bootstrap_lifespan -> arq_lifespan`
    - Redis pool is shared across the application
    - Jobs are queued in Redis, not in the database
"""

from fast_domain.arq.dependencies import close_redis_pool, get_redis_pool
from fast_domain.arq.lifespan import arq_lifespan

__all__ = [
    "get_redis_pool",
    "close_redis_pool",
    "arq_lifespan",
]
