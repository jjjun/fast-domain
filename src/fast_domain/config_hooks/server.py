import os
from dataclasses import dataclass
from math import floor

try:
    import resource
except ImportError:  # pragma: no cover - exercised by platforms without resource.
    resource = None


UVICORN_LIMIT_CONCURRENCY_NOFILE_RATIO = 0.5
UVICORN_LIMIT_CONCURRENCY_MIN = 128
UVICORN_LIMIT_CONCURRENCY_MAX = 8192


def _read_optional_int_env(name: str) -> int | None:
    raw_value = os.getenv(name)
    if raw_value is None:
        return None

    try:
        return int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


def _derive_uvicorn_limit_concurrency_from_nofile() -> int | None:
    if resource is None or not hasattr(resource, "RLIMIT_NOFILE"):
        return None

    soft_limit, _ = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hasattr(resource, "RLIM_INFINITY") and soft_limit == resource.RLIM_INFINITY:
        return UVICORN_LIMIT_CONCURRENCY_MAX

    derived = floor(soft_limit * UVICORN_LIMIT_CONCURRENCY_NOFILE_RATIO)
    return min(
        max(derived, UVICORN_LIMIT_CONCURRENCY_MIN),
        UVICORN_LIMIT_CONCURRENCY_MAX,
    )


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
    elif getattr(config, "uvicorn_limit_concurrency", None) is None:
        derived_limit_concurrency = _derive_uvicorn_limit_concurrency_from_nofile()
        if derived_limit_concurrency is not None:
            config.set_uvicorn_limit_concurrency(derived_limit_concurrency)

    backlog = _read_optional_int_env("FAST_DOMAIN_UVICORN_BACKLOG")
    if backlog is not None:
        try:
            config.set_uvicorn_backlog(backlog)
        except ValueError as exc:
            raise ValueError(
                "FAST_DOMAIN_UVICORN_BACKLOG must be greater than 0"
            ) from exc
