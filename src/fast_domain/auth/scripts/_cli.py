"""Shared helpers for auth operator CLIs."""

from __future__ import annotations

import getpass
from collections.abc import Callable


def load_models_quietly(context: str) -> None:
    """Best-effort model loading for standalone CLI commands."""
    try:
        from repom.utility import load_models

        load_models(context=context)
        print(f"Models loaded ({context})")
    except ImportError:
        pass
    except Exception as exc:  # pragma: no cover - environment dependent
        print(f"Warning: Failed to load models: {exc}")


def ensure_auth_users_table(
    migration_hint: str = "Run your database migrations to create it.",
) -> None:
    """Raise when the auth_users table is missing."""
    from repom.database import get_sync_engine
    from sqlalchemy import inspect

    if not inspect(get_sync_engine()).has_table("auth_users"):
        raise RuntimeError(f"auth_users table does not exist. {migration_hint}")


def prompt_email(value: str | None) -> str:
    """Return a non-empty email from a provided value or interactive prompt."""
    email = (value or "").strip() or input("Email: ").strip()
    if not email:
        raise ValueError("email must not be empty")
    return email


def prompt_password(value: str | None = None, *, label: str = "password") -> str:
    """Return a password from a provided value or confirmed getpass prompt."""
    if value:
        return value

    password = getpass.getpass(f"New {label}: ")
    confirmation = getpass.getpass(f"Confirm {label}: ")
    if password != confirmation:
        raise ValueError("password confirmation does not match")
    return password


def run_cli(action: Callable[[], None]) -> int:
    """Run a CLI action and map expected operator errors to exit code 1."""
    try:
        action()
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}")
        return 1
    return 0
