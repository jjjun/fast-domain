"""Configured deletion hooks used by auth integration tests."""

from __future__ import annotations

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from fast_domain.auth.models import User
from tests.fixtures.test_models.user_owned_row import UserOwnedRow

HOOK_EVENTS: list[tuple[str, int]] = []


def delete_user_owned_rows(session: Session, user: User) -> None:
    HOOK_EVENTS.append(("sync", user.id))
    session.execute(delete(UserOwnedRow).where(UserOwnedRow.user_id == user.id))


async def record_async_user_deletion(session: AsyncSession, user: User) -> None:
    HOOK_EVENTS.append(("async", user.id))


__all__ = ["HOOK_EVENTS", "delete_user_owned_rows", "record_async_user_deletion"]
