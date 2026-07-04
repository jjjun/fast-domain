import os
from dataclasses import dataclass


def _read_optional_int_env(name: str) -> int | None:
    raw_value = os.getenv(name)
    if raw_value is None:
        return None

    try:
        return int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


def apply_server_env_overrides(config: dataclass) -> None:
    """Apply server runtime overrides from environment variables."""
    if not hasattr(config, "server_port"):
        return

    server_port = _read_optional_int_env("FAST_DOMAIN_SERVER_PORT")
    if server_port is not None:
        config.server_port = server_port

    timeout_keep_alive = _read_optional_int_env(
        "FAST_DOMAIN_UVICORN_TIMEOUT_KEEP_ALIVE"
    )
    if timeout_keep_alive is not None:
        try:
            config.set_uvicorn_timeout_keep_alive(timeout_keep_alive)
        except ValueError as exc:
            raise ValueError(
                "FAST_DOMAIN_UVICORN_TIMEOUT_KEEP_ALIVE must be greater than "
                "or equal to 0"
            ) from exc

    limit_concurrency = _read_optional_int_env("FAST_DOMAIN_UVICORN_LIMIT_CONCURRENCY")
    if limit_concurrency is not None:
        try:
            config.set_uvicorn_limit_concurrency(limit_concurrency)
        except ValueError as exc:
            raise ValueError(
                "FAST_DOMAIN_UVICORN_LIMIT_CONCURRENCY must be greater than 0"
            ) from exc

    backlog = _read_optional_int_env("FAST_DOMAIN_UVICORN_BACKLOG")
    if backlog is not None:
        try:
            config.set_uvicorn_backlog(backlog)
        except ValueError as exc:
            raise ValueError(
                "FAST_DOMAIN_UVICORN_BACKLOG must be greater than 0"
            ) from exc
