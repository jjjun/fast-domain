from __future__ import annotations


def build_redis_settings():
    """Build arq RedisSettings from repom Redis configuration."""
    from arq.connections import RedisSettings
    from repom.config import config as repom_config

    return RedisSettings(
        host=repom_config.redis.host,
        port=repom_config.redis.port,
        database=repom_config.redis.database,
        password=repom_config.redis.password or None,
    )
