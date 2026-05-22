import os
from dataclasses import dataclass

TRUE_VALUES = {"1", "true", "yes", "on"}
FALSE_VALUES = {"0", "false", "no", "off"}


def _parse_bool_env(name: str, raw_value: str) -> bool:
    value = raw_value.strip().lower()
    if value in TRUE_VALUES:
        return True
    if value in FALSE_VALUES:
        return False
    raise ValueError(f"{name} must be a boolean value")


def _parse_positive_int_env(name: str, raw_value: str) -> int:
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc

    if value <= 0:
        raise ValueError(f"{name} must be greater than 0")
    return value


def apply_docker_autostart_env_overrides(config: dataclass) -> None:
    """Apply fast-domain Docker auto-start runtime overrides.

    This helper is intentionally scoped to FastDomainConfig. Docker auto-start is
    a fast-domain lifecycle policy, while DB / Redis connection values live in
    repom config.
    """
    if getattr(config, "package_name", None) != "fast_domain":
        return

    raw_postgres_auto_start = os.getenv("FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START")
    if raw_postgres_auto_start is not None:
        config.db.postgres_docker_auto_start = _parse_bool_env(
            "FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START",
            raw_postgres_auto_start,
        )

    raw_postgres_timeout = os.getenv("FAST_DOMAIN_POSTGRES_DOCKER_START_TIMEOUT")
    if raw_postgres_timeout is not None:
        config.db.postgres_docker_start_timeout = _parse_positive_int_env(
            "FAST_DOMAIN_POSTGRES_DOCKER_START_TIMEOUT",
            raw_postgres_timeout,
        )

    raw_redis_auto_start = os.getenv("FAST_DOMAIN_REDIS_DOCKER_AUTO_START")
    if raw_redis_auto_start is not None:
        config.arq.redis_docker_auto_start = _parse_bool_env(
            "FAST_DOMAIN_REDIS_DOCKER_AUTO_START",
            raw_redis_auto_start,
        )

    raw_redis_timeout = os.getenv("FAST_DOMAIN_REDIS_DOCKER_START_TIMEOUT")
    if raw_redis_timeout is not None:
        config.arq.redis_docker_start_timeout = _parse_positive_int_env(
            "FAST_DOMAIN_REDIS_DOCKER_START_TIMEOUT",
            raw_redis_timeout,
        )
