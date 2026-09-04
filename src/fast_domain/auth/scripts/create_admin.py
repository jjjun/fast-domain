"""CLI helpers for creating the initial admin user."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import select


def create_admin_user(
    email: str = "admin@localhost",
    password: str | None = None,
    role: str = "admin",
    display_name: Optional[str] = None,
    avatar_url: Optional[str] = None,
    bio: Optional[str] = None,
    tenant: str | None = None,
    session=None,
) -> None:
    """Create an admin user."""
    from repom.database import _db_manager

    from fast_domain.auth._config import load_auth_config_or_default
    from fast_domain.auth.manager import get_password_helper
    from fast_domain.auth.normalization import (
        is_admin_equivalent_role,
        normalize_email,
        normalize_tenant,
    )

    runtime = load_auth_config_or_default()
    auth_config = runtime.auth

    if not auth_config.enable:
        raise RuntimeError(
            "Authentication is not enabled. Set config.auth.enable = True in your config_hook."
        )

    if not password:
        raise RuntimeError(
            "An admin password is required. Set config.auth.default_admin_password "
            "or pass an explicit password."
        )

    auth_config.validate_production_safety(exec_env=runtime.exec_env)
    auth_config.validate_admin_password_for_environment(
        password=password,
        exec_env=runtime.exec_env,
    )

    resolved_tenant = normalize_tenant(tenant if tenant is not None else auth_config.tenant)
    if is_admin_equivalent_role(
        role, auth_config.default_admin_role
    ) and resolved_tenant != normalize_tenant(auth_config.tenant):
        raise ValueError("ADMIN_ROLE_REQUIRES_DEFAULT_TENANT")

    normalized_email = normalize_email(email)
    hashed_password = get_password_helper().hash(password)

    if session is None:
        with _db_manager.get_sync_session() as session:
            _create_user_in_session(
                session=session,
                email=normalized_email,
                hashed_password=hashed_password,
                role=role,
                display_name=display_name,
                avatar_url=avatar_url,
                bio=bio,
                tenant=resolved_tenant,
            )
            session.commit()
        return

    _create_user_in_session(
        session=session,
        email=normalized_email,
        hashed_password=hashed_password,
        role=role,
        display_name=display_name,
        avatar_url=avatar_url,
        bio=bio,
        tenant=resolved_tenant,
    )


def _create_user_in_session(
    session,
    email: str,
    hashed_password: str,
    role: str,
    display_name: Optional[str],
    avatar_url: Optional[str],
    bio: Optional[str],
    tenant: str,
):
    """Create a user in the given session."""
    from fast_domain.auth.models import User
    from fast_domain.auth.normalization import (
        derive_display_name,
        normalize_avatar_url,
        normalize_bio,
        normalize_role,
    )

    existing_user = session.execute(
        select(User).where(User.email == email, User.tenant == tenant)
    ).scalar_one_or_none()
    if existing_user:
        raise ValueError(f"User with email '{email}' already exists in tenant '{tenant}'.")

    new_user = User(
        email=email,
        hashed_password=hashed_password,
        role=normalize_role(role),
        tenant=tenant,
        display_name=derive_display_name(email, display_name),
        avatar_url=normalize_avatar_url(avatar_url),
        bio=normalize_bio(bio),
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
    print(f"  Tenant: {tenant}")
    print(f"  Role: {role}")
    print("  Superuser: False")


def create_admin_user_sync(tenant: str | None = None) -> None:
    """CLI entrypoint for creating the default admin user."""
    try:
        from repom.utility import load_models

        load_models(context="cli_create_admin")
        print("Models loaded for create-admin CLI")
    except ImportError:
        pass
    except Exception as exc:
        print(f"Warning: Failed to load models: {exc}")

    from fast_domain.auth._config import load_auth_config_or_default

    auth_config = load_auth_config_or_default().auth
    email = auth_config.default_admin_email
    password = auth_config.default_admin_password
    role = auth_config.default_admin_role

    try:
        create_admin_user(
            email=email,
            password=password,
            role=role,
            tenant=tenant,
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


def build_parser():
    """Build the interactive create-admin CLI parser."""
    import argparse

    parser = argparse.ArgumentParser(description="Create an admin user interactively")
    parser.add_argument("--email")
    parser.add_argument("--display-name")
    parser.add_argument(
        "--password",
        help="Prefer the interactive prompt to avoid shell history.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Interactive create-admin CLI entrypoint."""
    from fast_domain.auth.scripts import _cli

    args = build_parser().parse_args(argv)

    def action() -> None:
        _cli.load_models_quietly("create_admin_cli")
        _cli.ensure_auth_users_table()
        email = _cli.prompt_email(args.email)
        password = _cli.prompt_password(args.password, label="admin password")
        create_admin_user(
            email=email,
            password=password,
            role="admin",
            display_name=args.display_name,
        )

    return _cli.run_cli(action)


if __name__ == "__main__":
    create_admin_user_sync()
