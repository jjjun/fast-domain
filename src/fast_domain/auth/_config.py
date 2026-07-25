"""Runtime auth configuration loading helpers."""

from __future__ import annotations

from dataclasses import dataclass

from fast_domain.auth.config import AuthConfig


@dataclass(frozen=True)
class AuthRuntimeConfig:
    """Auth config and execution environment resolved for runtime use."""

    auth: AuthConfig
    exec_env: str | None


def load_auth_config_or_default() -> AuthRuntimeConfig:
    """Return the global auth config or fail when it cannot be loaded."""
    try:
        from fast_domain.config import config

        return AuthRuntimeConfig(auth=config.auth, exec_env=config.exec_env)
    except (ImportError, AttributeError) as exc:
        raise RuntimeError(
            "Authentication configuration is unavailable. Ensure fast_domain.config "
            "loads successfully before enabling authentication."
        ) from exc
