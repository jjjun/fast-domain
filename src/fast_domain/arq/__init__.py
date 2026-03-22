"""Arq Redis Pool integration for fast-domain.

Arq (Redis-based job queue) integration with automatic lifecycle management.

Features:
    - Optional Redis bootstrap before Arq pool initialization
    - Automatic Redis Pool initialization on FastAPI startup
    - Automatic Redis Pool cleanup on FastAPI shutdown
    - Simple API for enqueueing jobs
    - Configuration-based enabling (config.arq.enable)

Usage:
    1. Enable Arq in config_hook.py:
        ```python
        def hook_config(config):
            config.arq.enable = True
            config.arq.redis_host = "localhost"
            config.arq.redis_port = 6379  # 例: 環境に応じて設定
            return config
        ```

    2. Use in routes:
        ```python
        from fast_domain.arq import get_redis_pool

        @router.post("/jobs/enqueue")
        async def enqueue_job(job_data: JobData):
            redis = await get_redis_pool()
            job = await redis.enqueue_job("my_task", data=job_data)
            return {"job_id": job.job_id}
        ```

Installation:
    ```bash
    pip install fast-domain[arq]
    ```

Configuration:
    - config.arq.enable: Enable Arq integration (default: False)
    - config.arq.redis_host: Redis host (default: "localhost")
    - config.arq.redis_port: Redis port (default: 6379, 環境に応じてconfig_hook.pyで設定)
    - config.arq.redis_database: Redis database (default: 0)
    - config.arq.timeout: Connection timeout (default: 10)

Note:
    - When config.arq.enable = True, fast-domain auto-registers
      redis_bootstrap_lifespan -> arq_lifespan
    - Redis Pool is shared across the application (singleton pattern)
    - Jobs are queued in Redis, not in the database
"""

from fast_domain.arq.dependencies import get_redis_pool, close_redis_pool
from fast_domain.arq.lifespan import arq_lifespan

__all__ = [
    "get_redis_pool",
    "close_redis_pool",
    "arq_lifespan",
]
