"""Integration tests for implicit session handling in update/delete endpoints.

These tests verify that update_endpoint and delete_endpoint manage sessions
correctly even when the caller does not provide an explicit session argument.
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel
from repom.database import _db_manager
from repom.repositories import AsyncBaseRepository, BaseRepository

from fast_domain.decorators import delete_endpoint, update_endpoint
from fast_domain.dependencies import create_repository_instance
from tests.fixtures.test_models.user import User


class UserUpdate(BaseModel):
    name: str
    email: str


class UserRepository(BaseRepository[User]):
    """Pattern B repository for sync operations."""

    def __init__(self, session=None):
        super().__init__(User, session)


class AsyncUserRepository(AsyncBaseRepository[User]):
    """Pattern B repository for async operations."""

    def __init__(self, session=None):
        super().__init__(User, session)


@update_endpoint(UserRepository, lookup_field="id")
def update_user(user_id: int, payload: UserUpdate):
    """Sync update endpoint without explicit session argument."""
    pass


@delete_endpoint(UserRepository, lookup_field="id")
def delete_user(user_id: int):
    """Sync delete endpoint without explicit session argument."""
    pass


@update_endpoint(AsyncUserRepository, lookup_field="id")
async def update_user_async(user_id: int, payload: UserUpdate):
    """Async update endpoint without explicit session argument."""
    pass


@delete_endpoint(AsyncUserRepository, lookup_field="id")
async def delete_user_async(user_id: int):
    """Async delete endpoint without explicit session argument."""
    pass


def _create_user(name: str = "Original", email: str = "original@example.com") -> int:
    """Create a user using the implicit (managed) sync session."""
    with _db_manager.get_sync_session() as session:
        repo = create_repository_instance(UserRepository, session)
        user = User(name=name, email=email)
        repo.save(user)
        return user.id


async def _create_user_async(
    name: str = "Original", email: str = "original@example.com"
) -> int:
    """Create a user using the implicit (managed) async session."""
    async with _db_manager.get_async_session() as session:
        repo = create_repository_instance(AsyncUserRepository, session)
        user = User(name=name, email=email)
        await repo.save(user)
        return user.id


def test_update_endpoint_without_session_uses_managed_context(db_test):
    user_id = _create_user()

    payload = UserUpdate(name="Updated", email="updated@example.com")
    result = update_user(user_id=user_id, payload=payload)

    assert result["item"]["name"] == "Updated"
    assert result["item"]["email"] == "updated@example.com"

    updated = db_test.query(User).filter_by(id=user_id).one()
    assert updated.name == "Updated"
    assert updated.email == "updated@example.com"


def test_delete_endpoint_without_session_uses_managed_context(db_test):
    user_id = _create_user()

    result = delete_user(user_id=user_id)

    assert result["success"] is True
    assert result["item"]["id"] == user_id
    assert db_test.query(User).filter_by(id=user_id).first() is None


@pytest.mark.asyncio
async def test_update_endpoint_async_without_session(async_db_test):
    user_id = await _create_user_async()

    payload = UserUpdate(name="Async Updated", email="async@example.com")
    result = await update_user_async(user_id=user_id, payload=payload)

    assert result["item"]["name"] == "Async Updated"
    assert result["item"]["email"] == "async@example.com"

    updated = await async_db_test.get(User, user_id)
    assert updated is not None
    assert updated.name == "Async Updated"
    assert updated.email == "async@example.com"


@pytest.mark.asyncio
async def test_delete_endpoint_async_without_session(async_db_test):
    user_id = await _create_user_async()

    result = await delete_user_async(user_id=user_id)

    assert result["success"] is True
    assert result["item"]["id"] == user_id

    deleted = await async_db_test.get(User, user_id)
    assert deleted is None
