import os

import pytest
from repom.config import config as repom_config

from fast_domain.arq.dependencies import close_redis_pool, get_redis_pool
from fast_domain.config import config

# 実 Redis を使う integration test は opt-in で実行する。
USE_REAL_REDIS = os.getenv("USE_REAL_REDIS", "false").lower() == "true"
pytestmark = pytest.mark.allow_network


class TestArqIntegration:
    """Integration tests that touch a real Redis instance."""

    @pytest.mark.asyncio
    @pytest.mark.skipif(not USE_REAL_REDIS, reason="USE_REAL_REDIS=true required")
    async def test_get_redis_pool_with_real_redis(self):
        # Redis 接続値は repom.config.redis.* を真実とする (issue #134)。
        original = {
            "enable": config.arq.enable,
            "redis_host": repom_config.redis.host,
            "redis_port": repom_config.redis.port,
            "redis_database": repom_config.redis.database,
        }

        try:
            config.arq.enable = True
            repom_config.redis.host = os.getenv("REDIS_HOST", "localhost")
            repom_config.redis.port = int(os.getenv("REDIS_PORT", "6379"))
            repom_config.redis.database = int(os.getenv("REDIS_DB", "0"))

            pool = await get_redis_pool()
            result = await pool.ping()
            assert result in (b"PONG", "PONG", True)
        finally:
            await close_redis_pool()
            config.arq.enable = original["enable"]
            repom_config.redis.host = original["redis_host"]
            repom_config.redis.port = original["redis_port"]
            repom_config.redis.database = original["redis_database"]
