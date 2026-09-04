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

from typing import TYPE_CHECKING, Any, Callable, Generator, Optional

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

try:
    from sqlalchemy.ext.asyncio import AsyncSession
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "sqlalchemy[asyncio] is required for authenticated testing"
    ) from exc

if TYPE_CHECKING:
    from fast_domain.auth.config import TenantMount


SessionDependency = Callable[[], Generator[Session, None, None]]
AsyncSessionDependency = Callable[[], Generator[AsyncSession, None, None]]
GenericDependency = Callable[..., Any]


def mock_google_token_endpoint(
    monkeypatch: pytest.MonkeyPatch,
    handler: Callable[[str, dict[str, str]], httpx.Response],
) -> list[tuple[str, dict[str, str]]]:
    """Mock Google authorization-code exchanges and return captured requests."""
    requests: list[tuple[str, dict[str, str]]] = []

    class MockAsyncClient:
        def __init__(self, **kwargs: object) -> None:
            self.timeout = kwargs.get("timeout")

        async def __aenter__(self) -> MockAsyncClient:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def post(self, url: str, *, data: dict[str, str]) -> httpx.Response:
            requests.append((url, data))
            return handler(url, data)

    monkeypatch.setattr(
        "fast_domain.auth.api.routes.google.build_routed_async_httpx_client",
        lambda **_kwargs: MockAsyncClient(),
    )
    return requests


def create_auth_test_client(
    app: FastAPI,
    async_db_session: AsyncSession,
    auth_config: Optional[dict[str, Any]] = None,
    sync_db_session: Optional[Any] = None,
    transaction_dependency: Optional[GenericDependency] = None,
    tenant_mounts: Optional[list["TenantMount"]] = None,
) -> TestClient:
    """Create a ``TestClient`` with authentication enabled.

    This function configures the app with authentication settings and overrides
    database session dependencies:
    - ``get_user_db``: For FastAPI Users authentication (uses async_db_session)
    - ``get_async_db_session``: For async business logic endpoints
    - ``get_db_session``: For sync business logic endpoints (if sync_db_session provided)
    - Optional custom transaction dependency for write endpoints

    This ensures that both authentication and business logic endpoints use the
    same test database session, which is essential for transaction isolation
    and avoiding "database is locked" errors in SQLite.

    Args:
        app: FastAPI application instance.
        async_db_session: Async test database session (typically repom's
            ``async_db_test``). Used for authentication and async endpoints.
        auth_config: Optional authentication configuration overrides.
            Supported keys:
            - secret_key: JWT secret key
            - algorithm: JWT algorithm (default: "HS256")
            - access_token_expire_minutes: Token expiration (default: 30)
            - access_token_issuer / access_token_audience: JWT validation claims
            - private_key / public_key / key_id: RS256 signing and JWKS settings
        sync_db_session: Optional sync database session (typically repom's
            ``db_test``). If provided, overrides ``get_db_session`` to use
            this session, ensuring sync and async operations share the same
            transaction context. This is essential for SQLite and prevents
            "database is locked" errors.
        transaction_dependency: Optional dependency function to override with
            ``sync_db_session``. Use this when consumer project write endpoints
            depend on a transaction dependency such as
            ``repom.database.get_db_transaction``.
        tenant_mounts: Optional ``TenantMount`` list applied to
            ``config.auth.tenant_mounts``. For the HTTP routes of these mounts
            (e.g. ``POST /a/auth/login``) to exist on ``app``, apply the same
            list to ``config.auth.tenant_mounts`` before building ``app``'s
            auth router with ``create_auth_router()``; passing it here also
            keeps tenant-scoped dependencies (``require_tenant``,
            ``resolve_stream_auth_user``, ...) in sync with the mounts.

    Returns:
        Configured ``TestClient`` instance with authentication enabled.

    Examples:
        Basic usage (async only)::

            def test_auth(async_db_test):
                from fast_domain import create_app, load_routers
                app = create_app(routers=load_routers())
                client = create_auth_test_client(app, async_db_test)
                response = client.post("/auth/register", json={...})

        Sync/async mixed environment::

            def test_auth_mixed(async_db_test, db_test):
                from fast_domain import create_app, load_routers
                app = create_app(routers=load_routers())
                client = create_auth_test_client(
                    app,
                    async_db_test,
                    sync_db_session=db_test  # Share transaction
                )
                # Now both sync and async operations work together
                response = client.post("/auth/register", json={...})

        Custom config::

            client = create_auth_test_client(
                app,
                async_db_test,
                auth_config={"access_token_expire_minutes": 60}
            )

        Async business logic endpoint::

            # Your endpoint using get_async_db_session
            @router.get("/items")
            async def list_items(
                session: AsyncSession = Depends(get_async_db_session)
            ):
                result = await session.execute(select(Item))
                return result.scalars().all()

            # Test automatically uses the same async_db_test
            def test_list_items(async_db_test):
                client = create_auth_test_client(app, async_db_test)
                response = client.get("/items")
                assert response.status_code == 200
    """
    from fast_domain.config import config

    # Enable authentication
    config.auth.enable = True
    config.auth.secret_key = "test-secret-key-for-testing-only"
    config.auth.algorithm = "HS256"
    config.auth.access_token_expire_minutes = 30

    # Apply tenant mounts before configure_auth() rebuilds the mount registry.
    # Routes for these mounts only exist on `app` when `tenant_mounts` was
    # already applied to config.auth before the caller built `app`'s auth
    # router; this also makes the mounts usable by tenant-scoped dependencies
    # (require_tenant, resolve_stream_auth_user, ...) regardless of `app`'s
    # existing routes.
    if tenant_mounts is not None:
        config.auth.tenant_mounts = tenant_mounts

    # Apply custom auth config if provided
    if auth_config:
        for key, value in auth_config.items():
            if hasattr(config.auth, key):
                setattr(config.auth, key, value)

    from fast_domain.auth.backend import configure_auth

    configure_auth()

    # Override get_user_db dependency to provide async_db_test
    from fast_domain.auth.manager import TenantScopedUserDatabase, get_user_db

    async def override_get_user_db():
        from fast_domain.auth.models import User
        from fast_domain.auth.normalization import normalize_tenant

        yield TenantScopedUserDatabase(async_db_session, User, normalize_tenant(config.auth.tenant))

    app.dependency_overrides[get_user_db] = override_get_user_db

    # Override get_async_db_session for async business logic endpoints
    # Note: async_db_session is always provided (required parameter)
    # so we always override get_async_db_session
    try:
        from repom.database import get_async_db_session

        async def override_get_async_db_session():
            yield async_db_session

        app.dependency_overrides[get_async_db_session] = override_get_async_db_session
    except ImportError:
        # repom is not installed; skip async session override
        pass

    # Override get_db_session if sync_db_session is provided
    # This is essential for sync/async mixed environments (e.g., SQLite)
    # to avoid "database is locked" errors
    if sync_db_session is not None:
        try:
            from repom.database import get_db_session

            def override_get_db_session():
                yield sync_db_session

            app.dependency_overrides[get_db_session] = override_get_db_session
        except ImportError:
            # repom is not installed; skip sync session override
            pass

        if transaction_dependency is not None:
            def override_get_db_transaction():
                yield sync_db_session

            app.dependency_overrides[transaction_dependency] = (
                override_get_db_transaction
            )

    return TestClient(app)


def _clear_auth_overrides(
    app: FastAPI,
    auth_enabled: bool,
    extra_dependencies: Optional[list[GenericDependency]] = None,
) -> None:
    """Clear authentication-related dependency overrides and config."""
    from fast_domain.config import config

    try:
        # Clear get_user_db override
        from fast_domain.auth.manager import get_user_db
        if app.dependency_overrides.get(get_user_db):
            del app.dependency_overrides[get_user_db]
    except Exception:
        # Clearing overrides should never break tests
        pass

    # Clear get_async_db_session override if it was set
    try:
        from repom.database import get_async_db_session
        if app.dependency_overrides.get(get_async_db_session):
            del app.dependency_overrides[get_async_db_session]
    except (ImportError, Exception):
        # repom not installed or other error; safe to ignore
        pass

    # Clear get_db_session override if it was set
    try:
        from repom.database import get_db_session
        if app.dependency_overrides.get(get_db_session):
            del app.dependency_overrides[get_db_session]
    except (ImportError, Exception):
        # repom not installed or other error; safe to ignore
        pass

    for dependency in extra_dependencies or []:
        try:
            if app.dependency_overrides.get(dependency):
                del app.dependency_overrides[dependency]
        except Exception:
            pass

    # Disable auth
    config.auth.enable = auth_enabled


@pytest.fixture
def auth_client_factory(
    async_db_test: AsyncSession,
    db_test: Any,
) -> Callable[
    [FastAPI, Optional[dict[str, Any]], Optional[Any], Optional[GenericDependency]],
    TestClient,
]:
    """Pytest fixture that produces authenticated ``TestClient`` instances.

    This factory creates TestClient instances with authentication enabled,
    using the provided async database session. Optionally, a sync database
    session can be used for sync/async mixed environments. It tracks created
    apps and clears dependency overrides on teardown.

    Args:
        async_db_test: Async test database session from conftest.py.
        db_test: Sync test database session from conftest.py, used as the
            default sync_db_session.

    Returns:
        Factory function that creates authenticated TestClient instances.

    Examples:
        Basic usage::

            def test_multiple_auth_clients(auth_client_factory):
                from fast_domain import create_app, load_routers

                app1 = create_app(routers=load_routers())
                client1 = auth_client_factory(app1)

                app2 = create_app(routers=load_routers())
                client2 = auth_client_factory(
                    app2,
                    auth_config={"access_token_expire_minutes": 60}
                )

        Sync/async mixed environment::

            def test_with_mixed_sessions(auth_client_factory):
                from fast_domain import create_app, load_routers

                app = create_app(routers=load_routers())
                # db_test is automatically used if available
                client = auth_client_factory(app)
    """

    from fast_domain.config import config

    created_apps: list[tuple[FastAPI, Optional[GenericDependency]]] = []
    auth_enabled = config.auth.enable

    def _factory(
        app: FastAPI,
        auth_config: Optional[dict[str, Any]] = None,
        sync_db_session: Optional[Any] = None,
        transaction_dependency: Optional[GenericDependency] = None,
        tenant_mounts: Optional[list["TenantMount"]] = None,
    ) -> TestClient:
        # Use provided sync_db_session, or fall back to db_test from fixture
        session_to_use = sync_db_session if sync_db_session is not None else db_test
        client = create_auth_test_client(
            app,
            async_db_test,
            auth_config,
            sync_db_session=session_to_use,
            transaction_dependency=transaction_dependency,
            tenant_mounts=tenant_mounts,
        )
        created_apps.append((app, transaction_dependency))
        return client

    def _teardown() -> None:
        for app, transaction_dependency in created_apps:
            extra_dependencies = (
                [transaction_dependency] if transaction_dependency is not None else None
            )
            _clear_auth_overrides(
                app,
                extra_dependencies=extra_dependencies,
                auth_enabled=auth_enabled,
            )

    try:
        yield _factory
    finally:
        _teardown()


@pytest.fixture
def auth_api_client(async_db_test: AsyncSession, auth_client_factory):  # type: ignore[override]
    """Pytest fixture: Authenticated ``TestClient`` for default ``fast_domain.app``.

    This is the most convenient fixture for authenticated testing. It creates
    a TestClient with authentication enabled for the default fast_domain app,
    configured via ``config.router_paths``.

    Args:
        async_db_test: Async test database session (auto-provided by pytest).
        auth_client_factory: Factory fixture (auto-provided by pytest).

    Returns:
        Authenticated TestClient instance.

    Examples::

        def test_register_user(auth_api_client):
            response = auth_api_client.post(
                "/auth/register",
                json={
                    "email": "test@example.com",
                    "password": "password123"
                }
            )
            assert response.status_code == 201

        def test_get_current_user(auth_api_client):
            # Create and login user
            auth_data = create_test_user_with_role(auth_api_client)

            # Access protected endpoint
            response = authenticated_request(
                auth_api_client,
                "GET",
                "/auth/me",
                auth_data["access_token"]
            )
            assert response.status_code == 200
    """
    from fastapi import FastAPI

    from fast_domain.config import config

    # Enable auth before creating app
    config.auth.enable = True

    # Create app and manually include auth routes
    app = FastAPI()

    # create_auth_router() は既に prefix="/auth" を設定しているので
    # ここでは prefix を指定しない
    from fast_domain.auth.api.routes import create_auth_router
    auth_router = create_auth_router()
    app.include_router(auth_router)

    return auth_client_factory(app)
