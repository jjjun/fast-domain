from __future__ import annotations


def build_redis_settings():
    """Build arq RedisSettings from repom Redis configuration."""
    from arq.connections import RedisSettings
    from repom.config import config as repom_config

    connection_kwargs = repom_config.redis.connection_kwargs()
    return RedisSettings(
        host=connection_kwargs["host"],
        port=connection_kwargs["port"],
        database=connection_kwargs["db"],
        password=connection_kwargs["password"],
    )
