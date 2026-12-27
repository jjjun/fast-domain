"""Session calls and field values of the ``fast_domain.testing`` user helpers.

The helpers run against sessions that only record their calls, so these tests
need no database.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Any
from unittest.mock import Mock

import pytest
from repom.database import get_async_db_session

from fast_domain.auth.manager import get_password_helper
from fast_domain.auth.models import User
from fast_domain.config import config
from fast_domain.testing import (
    create_db_test_users,
    create_db_test_users_sync,
    create_test_user_with_role,
)


class _RecordingSession:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    def add(self, user: Any) -> None:
        self.calls.append(("add", user))

    def commit(self) -> None:
        self.calls.append(("commit", None))

    def refresh(self, user: Any) -> None:
        self.calls.append(("refresh", user))


class _RecordingAsyncSession(_RecordingSession):
    """Like ``AsyncSession``: ``add`` is a plain call, the other two are awaited."""

    async def commit(self) -> None:
        self.calls.append(("commit", None))

    async def refresh(self, user: Any) -> None:
        self.calls.append(("refresh", user))


@dataclass
class _Variant:
    function_name: str
    session: _RecordingSession

    async def create(self, **kwargs: Any) -> list:
        if self.function_name == "create_db_test_users":
            return await create_db_test_users(self.session, **kwargs)
        return create_db_test_users_sync(self.session, **kwargs)


@pytest.fixture(params=["create_db_test_users", "create_db_test_users_sync"])
def variant(request) -> _Variant:
    if request.param == "create_db_test_users":
        return _Variant(request.param, _RecordingAsyncSession())
    return _Variant(request.param, _RecordingSession())


async def test_users_are_added_in_order_then_committed_then_refreshed(variant):
    users = await variant.create(count=3)

    assert [type(user) for user in users] == [User, User, User]
    assert variant.session.calls == [
        ("add", users[0]),
        ("add", users[1]),
        ("add", users[2]),
        ("commit", None),
        ("refresh", users[0]),
        ("refresh", users[1]),
        ("refresh", users[2]),
    ]


async def test_zero_users_still_commits(variant):
    assert await variant.create(count=0) == []
    # How it works today, not a requirement: an empty request still commits.
    assert variant.session.calls == [("commit", None)]


async def test_user_fields(variant):
    users = await variant.create(
        count=2,
        role="editor",
        password="secret-pass-1",
        email_prefix="Lead",
        email_domain="Example.COM",
        tenant=" acme ",
    )

    assert [user.email for user in users] == ["lead1@example.com", "lead2@example.com"]
    assert [user.display_name for user in users] == ["Lead1", "Lead2"]
    for user in users:
        assert user.role == "editor"
        assert user.tenant == "acme"
        assert user.is_active is True
        assert user.is_superuser is False
        assert user.is_verified is True
        assert user.avatar_url is None
        assert user.bio is None
        verified, _ = get_password_helper().verify_and_update(
            "secret-pass-1", user.hashed_password
        )
        assert verified is True
    # Each password is hashed on its own, so the salts differ.
    assert users[0].hashed_password != users[1].hashed_password


async def test_default_tenant_comes_from_the_auth_configuration(variant, monkeypatch):
    monkeypatch.setattr(config.auth, "tenant", " main ")

    users = await variant.create(count=1)

    assert users[0].tenant == "main"


async def test_role_and_display_name_are_stored_as_given(variant):
    # Records today's values: unlike create_test_user_with_role(), these
    # helpers apply no default role and do not strip the display name.
    users = await variant.create(count=1, role="", email_prefix=" Lead ")

    assert users[0].role == ""
    assert users[0].display_name == " Lead 1"
    assert users[0].email == "lead 1@test.com"


async def test_missing_auth_feature_is_reported_with_the_called_function(
    variant, monkeypatch
):
    monkeypatch.setitem(sys.modules, "fast_domain.auth.manager", None)

    with pytest.raises(ImportError) as exc_info:
        await variant.create()

    assert str(exc_info.value) == (
        f"fast_domain.auth is required to use {variant.function_name}(). "
        "Make sure authentication is enabled in your project."
    )
    assert isinstance(exc_info.value.__cause__, ImportError)
    assert variant.session.calls == []


_DIRECT_INSERT_ARGUMENTS = {
    "email": " Direct@Example.com ",
    "password": "secret-pass-1",
    "display_name": "  Direct User ",
    "avatar_url": "https://example.com/a.png",
    "bio": "   ",
    # No mount serves this tenant, so the helper inserts directly and skips login.
    "tenant": "unserved",
}


def _assert_direct_insert(
    created: dict[str, Any], session: _RecordingSession, role: str
) -> None:
    user = session.calls[0][1]
    assert session.calls == [("add", user), ("commit", None), ("refresh", user)]
    assert type(user) is User
    verified, _ = get_password_helper().verify_and_update(
        "secret-pass-1", user.hashed_password
    )
    assert verified is True
    assert created == {
        "user": {
            "id": None,
            "email": "direct@example.com",
            "role": role,
            "tenant": "unserved",
            "display_name": "Direct User",
            "avatar_url": "https://example.com/a.png",
            "bio": None,
            "is_active": True,
            "is_superuser": False,
            "is_verified": True,
        },
        "access_token": None,
        "token_type": None,
        "csrf_token": None,
    }


def test_role_helper_inserts_through_a_passed_sync_session():
    session = _RecordingSession()
    client = Mock()

    created = create_test_user_with_role(
        client, **_DIRECT_INSERT_ARGUMENTS, role=" editor ", sync_db_session=session
    )

    _assert_direct_insert(created, session, role="editor")
    assert client.mock_calls == []


def test_role_helper_inserts_through_the_async_session_override():
    session = _RecordingAsyncSession()
    closed = []

    async def override():
        try:
            yield session
        finally:
            closed.append(True)

    client = Mock()
    client.app.dependency_overrides = {get_async_db_session: override}

    created = create_test_user_with_role(
        client, **_DIRECT_INSERT_ARGUMENTS, role=" admin "
    )

    _assert_direct_insert(created, session, role="admin")
    assert closed == [True]


def test_role_helper_requires_the_async_session_override_for_direct_insert():
    client = Mock()
    client.app.dependency_overrides = {}

    with pytest.raises(AssertionError) as exc_info:
        create_test_user_with_role(client, **_DIRECT_INSERT_ARGUMENTS)

    assert str(exc_info.value) == (
        "create_test_user_with_role requires get_async_db_session override "
        "for direct user creation"
    )
