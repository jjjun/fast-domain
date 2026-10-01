"""Validation helpers for optional fast-domain installation extras."""

from __future__ import annotations

from importlib.util import find_spec


class MissingOptionalDependencyError(ImportError):
    """Raised when an enabled feature's installation extra is missing."""


_EXTRA_MODULES: dict[str, tuple[str, ...]] = {
    "all": (
        "mcp",
        "arq",
        "PIL",
        "bs4",
        "requests",
        "fastapi_users",
        "fastapi_users_db_sqlalchemy",
        "pwdlib",
        "argon2",
        "psycopg",
        "asyncpg",
        "playwright",
        "aiosqlite",
        "yt_dlp",
    ),
    "ai": ("mcp",),
    "arq": ("arq",),
    "assets": ("PIL", "bs4", "requests"),
    "auth": ("fastapi_users", "fastapi_users_db_sqlalchemy", "pwdlib", "argon2"),
    "postgres": ("psycopg",),
    "postgres-async": ("asyncpg",),
    "screenshots": ("playwright",),
    "sqlite": ("aiosqlite",),
    "youtube": ("yt_dlp",),
}


def require_extra(extra: str) -> None:
    """Raise an actionable error when the named optional extra is unavailable."""
    missing_modules = [
        module for module in _EXTRA_MODULES[extra] if not _module_is_available(module)
    ]
    if missing_modules:
        raise MissingOptionalDependencyError(
            f"The '{extra}' feature requires optional dependencies that are not "
            f"installed. Install them with: pip install fast-domain[{extra}]"
        )


def extra_is_available(extra: str) -> bool:
    """Return whether every module provided by the named extra can be found."""
    return all(_module_is_available(module) for module in _EXTRA_MODULES[extra])


def _module_is_available(module: str) -> bool:
    try:
        return find_spec(module) is not None
    except ModuleNotFoundError:
        return False


def validate_enabled_extras(config) -> None:
    """Validate extras needed by enabled FastDomainConfig features."""
    database_backed_features = (
        config.auth.enable
        or config.assets.enable
        or config.errorlog.enable
        or config.tasks.enable
    )
    if config.auth.enable or config.info.enable:
        require_extra("auth")
    if config.arq.enable:
        require_extra("arq")
    if config.assets.enable:
        require_extra("assets")
        if config.assets.screenshot_enabled:
            require_extra("screenshots")
        if config.assets.youtube_download_enabled:
            require_extra("youtube")
    if config.ai.enable:
        require_extra("ai")
    if database_backed_features:
        _validate_database_extras()


def _validate_database_extras() -> None:
    """Validate the sync and async drivers used by repom for the configured DB."""
    from repom.config import config as repom_config

    if repom_config.db_type == "postgres":
        require_extra("postgres")
        require_extra("postgres-async")
    else:
        require_extra("sqlite")
