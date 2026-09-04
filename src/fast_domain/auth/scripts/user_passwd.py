"""CLI helpers for resetting user passwords."""

from __future__ import annotations

from sqlalchemy import select


def reset_user_password(
    email: str,
    password: str,
    tenant: str | None = None,
    session=None,
) -> None:
    """Reset a user's password."""
    from repom.database import _db_manager

    from fast_domain.auth._config import load_auth_config_or_default
    from fast_domain.auth.manager import get_password_helper
    from fast_domain.auth.normalization import normalize_email, normalize_tenant

    auth_config = load_auth_config_or_default().auth
    resolved_tenant = normalize_tenant(tenant if tenant is not None else auth_config.tenant)
    normalized_email = normalize_email(email)

    hashed_password = get_password_helper().hash(password)

    if session is None:
        with _db_manager.get_sync_session() as session:
            _set_password_in_session(
                session=session,
                email=normalized_email,
                hashed_password=hashed_password,
                tenant=resolved_tenant,
            )
            session.commit()
        return

    _set_password_in_session(
        session=session,
        email=normalized_email,
        hashed_password=hashed_password,
        tenant=resolved_tenant,
    )


def _set_password_in_session(session, email: str, hashed_password: str, tenant: str) -> None:
    """Set a user's hashed password in the given session."""
    from fast_domain.auth.models import User

    user = session.execute(
        select(User).where(User.email == email, User.tenant == tenant)
    ).scalar_one_or_none()
    if user is None:
        raise ValueError(f"User with email '{email}' does not exist in tenant '{tenant}'.")

    user.hashed_password = hashed_password
    session.flush()

    print("User password updated successfully!")
    print(f"  Email: {email}")
    print(f"  Tenant: {tenant}")


def build_parser():
    """Build the user password reset CLI parser."""
    import argparse

    parser = argparse.ArgumentParser(description="Reset a user's password interactively")
    parser.add_argument("--email", required=True)
    parser.add_argument("--tenant")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Interactive user password reset CLI entrypoint."""
    from fast_domain.auth.scripts import _cli

    args = build_parser().parse_args(argv)

    def action() -> None:
        _cli.load_models_quietly("user_passwd_cli")
        _cli.ensure_auth_users_table()
        email = _cli.prompt_email(args.email)
        password = _cli.prompt_password(label="password")
        reset_user_password(email=email, password=password, tenant=args.tenant)

    return _cli.run_cli(action)


if __name__ == "__main__":
    raise SystemExit(main())
