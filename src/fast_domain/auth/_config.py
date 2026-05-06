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
    """Return the global auth config, or a test-friendly fallback."""
    try:
        from fast_domain.config import config

        return AuthRuntimeConfig(auth=config.auth, exec_env=config.exec_env)
    except (ImportError, AttributeError):
        fallback = AuthConfig(enable=True, enable_cookie=False)
        return AuthRuntimeConfig(auth=fallback, exec_env=None)
