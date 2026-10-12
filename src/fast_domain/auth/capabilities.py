"""Persistence helpers for per-user boolean capabilities."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from repom import insert_for_dialect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth.models import UserCapability

_CAPABILITY_NAME_PATTERN = re.compile(r"[a-z0-9_-]{1,64}\Z")


def normalize_capability_name(name: str) -> str:
    """Validate a lowercase capability slug and return it unchanged."""
    if not isinstance(name, str) or _CAPABILITY_NAME_PATTERN.fullmatch(name) is None:
        raise ValueError("Capability name must be a lowercase slug of at most 64 characters")
    return name


async def get_capability(session: AsyncSession, user_id: int, name: str) -> bool:
    """Return a user's capability value, defaulting to false when no row exists."""
    capability_name = normalize_capability_name(name)
    result = await session.execute(
        select(UserCapability.value).where(
            UserCapability.user_id == user_id,
            UserCapability.name == capability_name,
        )
    )
    value = result.scalar_one_or_none()
    return bool(value) if value is not None else False


async def set_capability(
    session: AsyncSession,
    user_id: int,
    name: str,
    value: bool,
) -> None:
    """Insert or update a user's capability without committing the session."""
    capability_name = normalize_capability_name(name)
    now = datetime.now(timezone.utc)
    values = {
        "user_id": user_id,
        "name": capability_name,
        "value": value,
        "created_at": now,
        "updated_at": now,
    }
    statement = insert_for_dialect(session, UserCapability).values(**values)
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[UserCapability.user_id, UserCapability.name],
            set_={"value": value, "updated_at": now},
        )
    )


async def list_capabilities(session: AsyncSession, user_id: int) -> list[UserCapability]:
    """Return a user's capability rows ordered by name."""
    result = await session.execute(
        select(UserCapability)
        .where(UserCapability.user_id == user_id)
        .order_by(UserCapability.name.asc())
    )
    return list(result.scalars().all())
