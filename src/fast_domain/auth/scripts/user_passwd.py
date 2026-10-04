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
    from repom.database import get_reusable_sync_transaction

    from fast_domain.auth._config import load_auth_runtime
    from fast_domain.auth.normalization import normalize_email, normalize_tenant

    runtime = load_auth_runtime()
    auth_config = runtime.auth
    resolved_tenant = normalize_tenant(tenant if tenant is not None else auth_config.tenant)
    normalized_email = normalize_email(email)

    if session is None:
        with get_reusable_sync_transaction() as session:
            _set_password_in_session(
                session=session,
                email=normalized_email,
                password=password,
                tenant=resolved_tenant,
                auth_config=auth_config,
                exec_env=runtime.exec_env,
            )
        return

    _set_password_in_session(
        session=session,
        email=normalized_email,
        password=password,
        tenant=resolved_tenant,
        auth_config=auth_config,
        exec_env=runtime.exec_env,
    )


def _set_password_in_session(
    session,
    email: str,
    password: str,
    tenant: str,
    auth_config,
    exec_env: str | None,
) -> None:
    """Set a user's hashed password in the given session."""
    from fast_domain.auth.manager import get_password_helper, validate_password_for_role
    from fast_domain.auth.models import User, revoke_user_tokens

    user = session.execute(
        select(User).where(User.email == email, User.tenant == tenant)
    ).scalar_one_or_none()
    if user is None:
        raise ValueError(f"User with email '{email}' does not exist in tenant '{tenant}'.")

    validate_password_for_role(password, user.role, auth_config, exec_env)
    user.hashed_password = get_password_helper().hash(password)
    revoke_user_tokens(user)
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
