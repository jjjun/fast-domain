"""Tenant operations for authentication data."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping

from sqlalchemy import func, select, update
from sqlalchemy.engine import Connection

_TENANT_SLUG_PATTERN = re.compile(r"[a-z0-9_-]{1,50}\Z")


@dataclass(frozen=True)
class TenantRenameResult:
    """Counts and collision information from a tenant rename operation."""

    from_tenant: str
    to_tenant: str
    executed: bool
    row_counts: Mapping[str, int]
    collisions: Mapping[str, int]


class TenantRenameCollisionError(RuntimeError):
    """Raised when a tenant rename would violate an auth unique constraint."""

    def __init__(self, collisions: Mapping[str, int]):
        self.collisions = dict(collisions)
        constraint_names = ", ".join(self.collisions)
        super().__init__(
            "Tenant rename aborted due to collision on "
            f"{constraint_names}; no rows were changed."
        )


def rename_tenant(
    connection: Connection,
    from_tenant: str,
    to_tenant: str,
    *,
    execute: bool = False,
) -> TenantRenameResult:
    """Inspect or rename auth rows using the caller's transaction.

    The collision checks and updates run in the transaction owned by the caller.
    A concurrent insert can still race with the checks and surface as an
    ``IntegrityError`` from a unique constraint.
    """
    if not isinstance(from_tenant, str) or not _TENANT_SLUG_PATTERN.fullmatch(
        from_tenant
    ):
        raise ValueError("--from must be a lowercase tenant slug of 1 to 50 characters")
    if not isinstance(to_tenant, str) or not _TENANT_SLUG_PATTERN.fullmatch(
        to_tenant
    ):
        raise ValueError("--to must be a lowercase tenant slug of 1 to 50 characters")
    if from_tenant == to_tenant:
        raise ValueError("Source and destination tenant slugs must be different")

    # Importing these models at module load would create a config-hook import cycle.
    from fast_domain.auth.models import OAuthAccount, User

    user_table = User.__table__
    oauth_table = OAuthAccount.__table__
    source_user = user_table.alias()
    target_user = user_table.alias()
    source_oauth = oauth_table.alias()
    target_oauth = oauth_table.alias()

    row_counts = {
        "auth_users": connection.execute(
            select(func.count(user_table.c.id)).where(
                user_table.c.tenant == from_tenant
            )
        ).scalar_one(),
        "auth_oauth_accounts": connection.execute(
            select(func.count(oauth_table.c.id)).where(
                oauth_table.c.tenant == from_tenant
            )
        ).scalar_one(),
    }
    user_collisions = connection.execute(
        select(func.count(source_user.c.id))
        .select_from(source_user)
        .join(
            target_user,
            (target_user.c.tenant == to_tenant)
            & (target_user.c.email == source_user.c.email),
        )
        .where(source_user.c.tenant == from_tenant)
    ).scalar_one()
    oauth_collisions = connection.execute(
        select(func.count(source_oauth.c.id))
        .select_from(source_oauth)
        .join(
            target_oauth,
            (target_oauth.c.tenant == to_tenant)
            & (target_oauth.c.provider == source_oauth.c.provider)
            & (target_oauth.c.subject == source_oauth.c.subject),
        )
        .where(source_oauth.c.tenant == from_tenant)
    ).scalar_one()

    collisions = {}
    if user_collisions:
        collisions["uq_auth_users_tenant_email"] = user_collisions
    if oauth_collisions:
        collisions[
            "uq_auth_oauth_accounts_tenant_provider_subject"
        ] = oauth_collisions

    if not execute:
        return TenantRenameResult(
            from_tenant=from_tenant,
            to_tenant=to_tenant,
            executed=False,
            row_counts=row_counts,
            collisions=collisions,
        )
    if collisions:
        raise TenantRenameCollisionError(collisions)

    row_counts = {
        "auth_users": connection.execute(
            update(user_table)
            .where(user_table.c.tenant == from_tenant)
            .values(tenant=to_tenant)
        ).rowcount,
        "auth_oauth_accounts": connection.execute(
            update(oauth_table)
            .where(oauth_table.c.tenant == from_tenant)
            .values(tenant=to_tenant)
        ).rowcount,
    }
    return TenantRenameResult(
        from_tenant=from_tenant,
        to_tenant=to_tenant,
        executed=True,
        row_counts=row_counts,
        collisions={},
    )
