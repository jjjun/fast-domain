"""
Arq Redis Pool Dependencies

FastAPI で Arq Redis Pool を管理するためのユーティリティ
"""

import logging
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from arq.connections import ArqRedis
else:
    ArqRedis = Any

logger = logging.getLogger(__name__)

# グローバルな Redis プールインスタンス（FastAPI の lifespan で初期化）
_redis_pool: Optional["ArqRedis"] = None


async def get_redis_pool() -> "ArqRedis":
    """Redis プールを取得

    FastAPI の lifespan イベントで初期化されたプールを返す。
    初期化されていない場合は新しく作成する。

    Returns:
        ArqRedis: Redis 接続プール

    Raises:
        ImportError: arq パッケージがインストールされていない場合
        Exception: Redis 接続エラー

    Example:
        ```python
        from fast_domain.arq import get_redis_pool

        @router.post("/jobs/enqueue")
        async def enqueue_job(job_data: JobData):
            redis = await get_redis_pool()
            job = await redis.enqueue_job("my_task", data=job_data)
            return {"job_id": job.job_id}
        ```
    """
    global _redis_pool

    if _redis_pool is None:
        try:
            from arq import create_pool
            from arq.connections import RedisSettings
        except ImportError as e:
            logger.error(
                "arq package is not installed. "
                "Please install it with: pip install fast-domain[arq]"
            )
            raise ImportError(
                "arq package is required for Redis Pool. "
                "Install with: pip install fast-domain[arq]"
            ) from e

        from repom.config import config as repom_config

        from fast_domain.config import config

        if not config.arq.enable:
            raise RuntimeError(
                "Arq is not enabled. Set config.arq.enable = True in config_hook.py"
            )

        redis_settings = RedisSettings(
            host=repom_config.redis.host,
            port=repom_config.redis.port,
            database=repom_config.redis.database,
        )

        logger.info(
            f"Creating Redis Pool: {repom_config.redis.host}:{repom_config.redis.port}/{repom_config.redis.database}"
        )

        _redis_pool = await create_pool(redis_settings)

    return _redis_pool


async def close_redis_pool():
    """Redis プールを閉じる

    FastAPI のシャットダウンイベントで呼び出す。

    Example:
        ```python
        # Normally called automatically by lifespan
        await close_redis_pool()
        ```
    """
    global _redis_pool

    if _redis_pool is not None:
        logger.info("Closing Redis Pool...")
        await _redis_pool.close()
        _redis_pool = None
        logger.debug("Redis Pool closed")
