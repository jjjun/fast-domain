"""CLI helpers for creating the initial admin user."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import select


def _derive_display_name(email: str, display_name: Optional[str] = None) -> str:
    if display_name:
        normalized = display_name.strip()
        if normalized:
            return normalized[:100]

    local_part = email.split("@", 1)[0].strip()
    if local_part:
        return local_part[:100]
    return "admin"


def create_admin_user(
    email: str = "admin@localhost",
    password: str = "admin123",
    role: str = "admin",
    display_name: Optional[str] = None,
    avatar_url: Optional[str] = None,
    session=None,
) -> None:
    """Create an admin user."""
    from fast_domain.config import config
    from passlib.context import CryptContext
    from repom.database import _db_manager

    if not config.auth.enable:
        raise RuntimeError(
            "Authentication is not enabled. Set config.auth.enable = True in your config_hook."
        )

    config.auth.validate_production_safety(exec_env=config.exec_env)
    config.auth.validate_admin_password_for_environment(
        password=password,
        exec_env=config.exec_env,
    )

    pwd_context = CryptContext(schemes=[config.auth.password_hash_scheme], deprecated="auto")
    hashed_password = pwd_context.hash(password)

    if session is None:
        with _db_manager.get_sync_session() as session:
            _create_user_in_session(
                session=session,
                email=email,
                hashed_password=hashed_password,
                role=role,
                display_name=display_name,
                avatar_url=avatar_url,
            )
            session.commit()
        return

    _create_user_in_session(
        session=session,
        email=email,
        hashed_password=hashed_password,
        role=role,
        display_name=display_name,
        avatar_url=avatar_url,
    )


def _create_user_in_session(
    session,
    email: str,
    hashed_password: str,
    role: str,
    display_name: Optional[str],
    avatar_url: Optional[str],
):
    """Create a user in the given session."""
    from fast_domain.auth.models import User
    from fast_domain.auth.manager import normalize_avatar_url

    existing_user = session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if existing_user:
        raise ValueError(f"User with email '{email}' already exists.")

    new_user = User(
        email=email,
        hashed_password=hashed_password,
        role=role,
        display_name=_derive_display_name(email, display_name),
        avatar_url=normalize_avatar_url(avatar_url),
        is_active=True,
        is_verified=True,
        # is_superuser は DB / FastAPI Users 互換のためカラムとして残すが
        # fast-domain の認可ロジックでは role を正とする（Issue #057）
        is_superuser=False,
    )

    session.add(new_user)
    session.flush()

    print("Admin user created successfully!")
    print(f"  Email: {email}")
    print(f"  Role: {role}")
    print("  Superuser: False")


def create_admin_user_sync() -> None:
    """CLI entrypoint for creating the default admin user."""
    try:
        from repom.utility import load_models

        load_models(context="cli_create_admin")
        print("Models loaded for create-admin CLI")
    except ImportError:
        pass
    except Exception as exc:
        print(f"Warning: Failed to load models: {exc}")

    from fast_domain.config import config

    email = config.auth.default_admin_email
    password = config.auth.default_admin_password
    role = config.auth.default_admin_role

    try:
        create_admin_user(
            email=email,
            password=password,
            role=role,
        )
    except ValueError as exc:
        print(f"Error: {exc}")
        print(f"  User '{email}' already exists. Skipping creation.")
        raise SystemExit(1) from exc
    except RuntimeError as exc:
        print(f"Error: {exc}")
        raise SystemExit(1) from exc
    except Exception as exc:
        print(f"Unexpected error: {exc}")
        raise


if __name__ == "__main__":
    create_admin_user_sync()
