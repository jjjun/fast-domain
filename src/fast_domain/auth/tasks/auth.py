"""Invoke tasks for auth bootstrap operations."""

from __future__ import annotations

import re
from pathlib import Path

from repom.database import get_reusable_sync_transaction
from sqlalchemy import func, select, update
from sqlalchemy.orm import aliased

from fast_domain.auth.models import OAuthAccount, User
from fast_domain.auth.normalization import normalize_tenant
from fast_domain.auth.ops import (
    KeyPairResult,
    build_auth_status,
    default_auth_audience,
    default_auth_issuer,
    default_auth_key_dir,
    default_auth_key_id,
    default_auth_package_name,
    format_hook_config_call_snippet,
    format_hook_config_snippet,
    format_status_lines,
    run_auth_doctor,
)
from fast_domain.auth.ops import (
    generate_rs256_keypair as generate_rs256_keypair_files,
)
from fast_domain.auth.reclaim import reclaim_unverified_user
from fast_domain.auth.scripts.create_admin import create_admin_user_sync
from fast_domain.cli.formatting import format_diagnostic_lines, should_use_color
from fast_domain.invoke import task

_TENANT_SLUG_PATTERN = re.compile(r"[a-z0-9_-]{1,50}\Z")


@task
def create_admin(c, tenant=None):
    """Create the initial admin user from auth config defaults."""
    del c
    create_admin_user_sync(tenant=tenant)


@task(
    name="reclaim-linked-unverified",
    help={
        "tenant": "Limit the reclaim to one tenant",
        "apply": "Reclaim credentials; without this flag, only show matching user ids",
    },
)
def reclaim_linked_unverified(c, tenant=None, apply=False):
    """Reclaim credentials for unverified users with a linked Google account."""
    del c
    resolved_tenant = normalize_tenant(tenant) if tenant is not None else None
    statement = (
        select(User)
        .join(OAuthAccount, OAuthAccount.user_id == User.id)
        .where(
            OAuthAccount.tenant == User.tenant,
            OAuthAccount.provider == "google",
            User.is_verified.is_(False),
        )
        .distinct()
        .order_by(User.tenant, User.id)
    )
    if resolved_tenant is not None:
        statement = statement.where(User.tenant == resolved_tenant)

    users_by_tenant: dict[str, list[int]] = {}
    with get_reusable_sync_transaction() as session:
        users = session.scalars(statement).all()
        for user in users:
            if apply:
                if reclaim_unverified_user(user):
                    users_by_tenant.setdefault(user.tenant, []).append(user.id)
            else:
                users_by_tenant.setdefault(user.tenant, []).append(user.id)

    if apply:
        if not users_by_tenant:
            target = resolved_tenant if resolved_tenant is not None else "all"
            print(f"tenant={target} reclaimed=0")
            return
        print("Linked unverified account reclaim applied.")
        for tenant_name, user_ids in users_by_tenant.items():
            print(f"tenant={tenant_name} reclaimed={len(user_ids)}")
        return

    if not users_by_tenant:
        target = resolved_tenant if resolved_tenant is not None else "all"
        print(f"tenant={target} count=0 user_ids=[]")
        return
    print("Dry run: no accounts were changed.")
    for tenant_name, user_ids in users_by_tenant.items():
        print(f"tenant={tenant_name} count={len(user_ids)} user_ids={user_ids}")


@task(
    name="rename-tenant",
    argument_aliases={"from_tenant": ("from",), "to_tenant": ("to",)},
    help={
        "from-tenant": "Current lowercase tenant slug",
        "to-tenant": "New lowercase tenant slug",
        "execute": "Apply the rename; without this flag, only show row counts",
    },
)
def rename_tenant(c, from_tenant, to_tenant, execute=False):
    """Rename a tenant's auth user and OAuth rows after collision checks."""
    del c
    if not _TENANT_SLUG_PATTERN.fullmatch(from_tenant):
        raise ValueError("--from must be a lowercase tenant slug of 1 to 50 characters")
    if not _TENANT_SLUG_PATTERN.fullmatch(to_tenant):
        raise ValueError("--to must be a lowercase tenant slug of 1 to 50 characters")
    if from_tenant == to_tenant:
        raise ValueError("Source and destination tenant slugs must be different")

    source_user = aliased(User)
    target_user = aliased(User)
    source_oauth = aliased(OAuthAccount)
    target_oauth = aliased(OAuthAccount)

    with get_reusable_sync_transaction() as session:
        user_count = session.scalar(
            select(func.count(User.id)).where(User.tenant == from_tenant)
        )
        oauth_count = session.scalar(
            select(func.count(OAuthAccount.id)).where(
                OAuthAccount.tenant == from_tenant
            )
        )

        user_collisions = session.scalar(
            select(func.count(source_user.id))
            .select_from(source_user)
            .join(
                target_user,
                (target_user.tenant == to_tenant)
                & (target_user.email == source_user.email),
            )
            .where(source_user.tenant == from_tenant)
        )
        oauth_collisions = session.scalar(
            select(func.count(source_oauth.id))
            .select_from(source_oauth)
            .join(
                target_oauth,
                (target_oauth.tenant == to_tenant)
                & (target_oauth.provider == source_oauth.provider)
                & (target_oauth.subject == source_oauth.subject),
            )
            .where(source_oauth.tenant == from_tenant)
        )
        collisions = []
        if user_collisions:
            collisions.append("uq_auth_users_tenant_email")
        if oauth_collisions:
            collisions.append("uq_auth_oauth_accounts_tenant_provider_subject")

        print(
            "Warning: executing this rename invalidates login device cookies "
            f"and rate-limit counters bound to tenant {from_tenant!r}."
        )
        if not execute:
            print("Dry run: no rows were changed.")
            print(f"auth_users: {user_count} rows")
            print(f"auth_oauth_accounts: {oauth_count} rows")
            if collisions:
                print("Collisions would abort --execute: " + ", ".join(collisions))
            return
        if collisions:
            raise RuntimeError(
                "Tenant rename aborted due to collision on "
                f"{', '.join(collisions)}; no rows were changed."
            )

        session.execute(
            update(User)
            .where(User.tenant == from_tenant)
            .values(tenant=to_tenant)
        )
        session.execute(
            update(OAuthAccount)
            .where(OAuthAccount.tenant == from_tenant)
            .values(tenant=to_tenant)
        )

    print("Tenant rename applied.")
    print(f"auth_users: {user_count} rows updated")
    print(f"auth_oauth_accounts: {oauth_count} rows updated")


@task
def status(c):
    """Show effective auth JWT settings without secret material."""
    del c
    from fast_domain.config import config

    for line in format_status_lines(build_auth_status(config)):
        print(line)


@task
def doctor(
    c,
    expected_issuer=None,
    expected_audience=None,
    base_url=None,
    no_color=False,
    strict=False,
):
    """Diagnose auth JWT settings and optional JWKS endpoint availability."""
    del c
    from fast_domain.config import config

    diagnostics = run_auth_doctor(
        config,
        expected_issuer=expected_issuer,
        expected_audience=expected_audience,
        base_url=base_url,
    )
    use_color = should_use_color(color=False if no_color else None)
    for line in format_diagnostic_lines(diagnostics, color=use_color):
        print(line)

    if strict and any(item.level == "fail" for item in diagnostics):
        raise SystemExit(1)


@task
def generate_rs256_keypair(
    c,
    out_dir=None,
    key_id=None,
    issuer=None,
    audience=None,
    force=False,
    key_size=2048,
):
    """Generate an RS256 key pair under data_path/secrets/auth by default."""
    del c
    from fast_domain.config import config

    target_dir = Path(out_dir) if out_dir else default_auth_key_dir(config)
    resolved_key_id = key_id or default_auth_key_id(config)
    resolved_issuer = issuer or default_auth_issuer(config)
    resolved_audience = audience or default_auth_audience(config)
    resolved_package_name = default_auth_package_name(config)
    existing_result = KeyPairResult(
        private_key_path=target_dir / f"{resolved_key_id}-private.pem",
        public_key_path=target_dir / f"{resolved_key_id}-public.pem",
        key_id=resolved_key_id,
    )

    existing = [
        path
        for path in (existing_result.private_key_path, existing_result.public_key_path)
        if path.exists()
    ]
    if existing and not force:
        names = ", ".join(path.name for path in existing)
        if len(existing) == 2:
            print("existing key pair found; no files were overwritten.")
            print(f"  key_id     : {existing_result.key_id}")
            print(f"  private_key: {existing_result.private_key_path}")
            print(f"  public_key : {existing_result.public_key_path}")
            print("")
            print("Use --force to overwrite these files, or --key-id to create another key pair.")
            print("")
            _print_hook_config_templates(
                existing_result,
                issuer=resolved_issuer,
                audience=resolved_audience,
                package_name=resolved_package_name,
                use_default_key_dir=out_dir is None,
            )
            return

        print(f"error: found a partial existing key pair: {names}")
        print("No files were overwritten.")
        print("Use --force to replace the partial key pair, or --key-id to create another key pair.")
        raise SystemExit(1)

    result = generate_rs256_keypair_files(
        out_dir=target_dir,
        key_id=resolved_key_id,
        force=force,
        key_size=key_size,
    )

    print("generated:")
    print(f"  key_id     : {result.key_id}")
    print(f"  private_key: {result.private_key_path}")
    print(f"  public_key : {result.public_key_path}")
    print("")
    _print_hook_config_templates(
        result,
        issuer=resolved_issuer,
        audience=resolved_audience,
        package_name=resolved_package_name,
        use_default_key_dir=out_dir is None,
    )


def _print_hook_config_templates(
    result: KeyPairResult,
    *,
    issuer: str,
    audience: str,
    package_name: str,
    use_default_key_dir: bool,
) -> None:
    print("Add this to config_hook.py:")
    print("")
    print("```:config_hook.py")
    for line in format_hook_config_snippet(
        result,
        issuer=issuer,
        audience=audience,
        use_default_key_dir=use_default_key_dir,
    ):
        print(line)
    print("")
    for line in format_hook_config_call_snippet(package_name=package_name):
        print(line)
    print("```")
