"""
Arq Redis Pool Lifecycle Management

FastAPI lifespan フックで Arq Redis Pool を管理する
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

logger = logging.getLogger(__name__)


@asynccontextmanager
async def arq_lifespan(app: FastAPI):
    """Arq Redis Pool のライフサイクル管理

    起動時:
        - Redis Pool を初期化
        - 接続確認（ping）
    終了時:
        - Pool をクローズ

    Args:
        app: FastAPI アプリケーションインスタンス

    Raises:
        ImportError: arq パッケージがインストールされていない場合
        Exception: Redis 接続エラー時

    Example:
        ```python
        # Automatically registered when config.arq.enable = True
        # Or manually:
        from fast_domain.arq import arq_lifespan

        app = FastAPI(lifespan=arq_lifespan)
        ```
    """
    from fast_domain.arq.dependencies import close_redis_pool, get_redis_pool

    # 起動時処理
    logger.info("🚀 Initializing Arq Redis Pool...")
    try:
        pool = await get_redis_pool()
        # 接続確認
        pong = await pool.ping()
        logger.info(f"✅ Arq Redis Pool initialized successfully (ping: {pong})")
    except ImportError as e:
        logger.error(f"❌ Failed to initialize Arq Redis Pool: {e}")
        logger.error("Install arq with: pip install fast-domain[arq]")
        raise
    except Exception as e:
        logger.error(f"❌ Failed to initialize Arq Redis Pool: {e}")
        raise

    yield

    # 終了時処理
    logger.info("🔄 Closing Arq Redis Pool...")
    try:
        await close_redis_pool()
        logger.info("✅ Arq Redis Pool closed successfully")
    except Exception as e:
        logger.error(f"❌ Failed to close Arq Redis Pool: {e}")
        # Don't raise on shutdown to allow graceful termination
