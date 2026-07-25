"""FastAPI testing utilities for sharing a repom test session.

This module provides testing utilities for fast-domain projects:

Basic Testing:
    - create_test_client: Create TestClient with sync DB session
    - test_client_factory: Factory fixture for sync clients
    - api_client: Default app client (sync)

Authenticated Testing:
    - create_auth_test_client: Create TestClient with auth enabled
    - auth_client_factory: Factory fixture for auth clients
    - auth_api_client: Default app client with auth (async)

Helper Functions:
    - get_auth_headers: Generate auth headers from token
    - create_test_user_with_role: Create user and get token
    - authenticated_request: Make authenticated HTTP request

Examples:
    Basic CRUD testing::

        def test_list_users(api_client):
            response = api_client.get("/users")
            assert response.status_code == 200

    Authenticated testing::

        def test_get_current_user(auth_api_client):
            # Create user and get token
            auth_data = create_test_user_with_role(
                auth_api_client,
                role=UserRole.ADMIN
            )

            # Make authenticated request
            response = authenticated_request(
                auth_api_client,
                "GET",
                "/auth/me",
                auth_data["access_token"]
            )
            assert response.status_code == 200
"""

from __future__ import annotations

from typing import Any, Callable, Generator, Optional

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

try:  # noqa: SIM105 - import fallback is intentional
    from repom.database import get_db_session as _default_get_db_session
except ImportError as exc:  # pragma: no cover - repom is required at runtime
    raise ImportError(
        "repom is required to use fast_domain.testing utilities"
    ) from exc

try:
    from sqlalchemy.ext.asyncio import AsyncSession
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "sqlalchemy[asyncio] is required for authenticated testing"
    ) from exc


SessionDependency = Callable[[], Generator[Session, None, None]]
AsyncSessionDependency = Callable[[], Generator[AsyncSession, None, None]]
GenericDependency = Callable[..., Any]


def create_test_client(
    app: FastAPI,
    db_session: Session,
    session_dependency: Optional[SessionDependency] = None,
) -> TestClient:
    """Create a ``TestClient`` that reuses the provided ``db_session``.

    The helper wraps FastAPI's ``dependency_overrides`` so that
    ``Depends(get_db_session)`` returns the same session instance created by
    repom's ``db_test`` fixture. This keeps API requests and test code within
    the same transaction/rollback boundary.

    Args:
        app: FastAPI application instance.
        db_session: Test database session (typically repom's ``db_test``).
        session_dependency: Dependency function to override. Defaults to
            ``repom.session.get_db_session``.

    Returns:
        Configured ``TestClient`` instance.
    """

    dependency = session_dependency or _default_get_db_session

    def override_get_session() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[dependency] = override_get_session

    return TestClient(app)


def _clear_dependency_overrides(app: FastAPI, dependency: SessionDependency) -> None:
    """Remove an override if it exists."""
    try:
        if app.dependency_overrides.get(dependency):
            del app.dependency_overrides[dependency]
    except Exception:
        # Clearing overrides should never break tests; swallow unexpected errors.
        pass


@pytest.fixture
def test_client_factory(
    db_test: Session,
) -> Callable[[FastAPI, Optional[SessionDependency]], TestClient]:
    """Pytest fixture that produces ``TestClient`` instances sharing ``db_test``.

    The factory tracks created apps and clears dependency overrides on teardown
    to avoid cross-test leakage.
    """

    created: list[tuple[FastAPI, SessionDependency]] = []

    def _factory(
        app: FastAPI,
        session_dependency: Optional[SessionDependency] = None,
    ) -> TestClient:
        dependency = session_dependency or _default_get_db_session
        client = create_test_client(app, db_test, dependency)
        created.append((app, dependency))
        return client

    def _teardown() -> None:
        for app, dependency in created:
            _clear_dependency_overrides(app, dependency)

    try:
        yield _factory
    finally:
        _teardown()


@pytest.fixture
def api_client(db_test: Session, test_client_factory):  # type: ignore[override]
    """Pytest fixture: ``TestClient`` for the default ``fast_domain.app``.

    Uses the routers configured via ``config.router_paths``. This is a
    convenience for projects that rely on the standard application object.
    """

    from fast_domain import app  # Lazy load to honour config.router_paths

    return test_client_factory(app)

