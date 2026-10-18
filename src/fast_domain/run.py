"""Entry point for running the FastAPI application with uvicorn."""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn

from fast_domain.config import config as default_config


def _is_development_env(exec_env: str | None) -> bool:
    return (exec_env or "").strip().lower() == "dev"


def _reload_is_disabled() -> bool:
    return os.getenv("FAST_DOMAIN_DISABLE_RELOAD", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _get_reload_dirs() -> list[str] | None:
    """Return existing directories watched by uvicorn reload in development."""
    project_root = Path(default_config.root_path)
    reload_dir_candidates = [
        project_root / "src" / "fast_domain",
        project_root / "src",
    ]
    reload_dirs = [str(d) for d in reload_dir_candidates if d.exists() and d.is_dir()]
    return reload_dirs or None


def main() -> None:
    """Launch the uvicorn server."""
    is_dev = _is_development_env(default_config.exec_env) and not _reload_is_disabled()

    uvicorn.run(
        "fast_domain:app",
        host="0.0.0.0",
        port=default_config.server_port,
        reload=is_dev,
        reload_dirs=_get_reload_dirs() if is_dev else None,
        timeout_graceful_shutdown=5,
        timeout_keep_alive=default_config.uvicorn_timeout_keep_alive,
        limit_concurrency=default_config.uvicorn_limit_concurrency,
        backlog=default_config.uvicorn_backlog,
        forwarded_allow_ips=default_config.uvicorn_forwarded_allow_ips,
    )


if __name__ == "__main__":
    main()
