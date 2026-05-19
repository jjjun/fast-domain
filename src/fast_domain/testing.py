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


# ========================================
# Authenticated Testing Support
# ========================================


def create_auth_test_client(
    app: FastAPI,
    async_db_session: AsyncSession,
    auth_config: Optional[dict[str, Any]] = None,
    sync_db_session: Optional[Any] = None,
    transaction_dependency: Optional[GenericDependency] = None,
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

    # Apply custom auth config if provided
    if auth_config:
        for key, value in auth_config.items():
            if hasattr(config.auth, key):
                setattr(config.auth, key, value)

    from fast_domain.auth.backend import configure_auth

    configure_auth()

    # Override get_user_db dependency to provide async_db_test
    from fast_domain.auth.manager import get_user_db

    async def override_get_user_db():
        from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase

        from fast_domain.auth.models import User
        yield SQLAlchemyUserDatabase(async_db_session, User)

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
        from repom.async_session import get_async_db_session
        if app.dependency_overrides.get(get_async_db_session):
            del app.dependency_overrides[get_async_db_session]
    except (ImportError, Exception):
        # repom not installed or other error; safe to ignore
        pass

    # Clear get_db_session override if it was set
    try:
        from repom.session import get_db_session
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
    config.auth.enable = False


@pytest.fixture
def auth_client_factory(
    async_db_test: AsyncSession,
    db_test: Optional[Any] = None,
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
        db_test: Optional sync test database session from conftest.py.
                 If provided, will be used as the default sync_db_session.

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

    created_apps: list[tuple[FastAPI, Optional[GenericDependency]]] = []

    def _factory(
        app: FastAPI,
        auth_config: Optional[dict[str, Any]] = None,
        sync_db_session: Optional[Any] = None,
        transaction_dependency: Optional[GenericDependency] = None,
    ) -> TestClient:
        # Use provided sync_db_session, or fall back to db_test from fixture
        session_to_use = sync_db_session if sync_db_session is not None else db_test
        client = create_auth_test_client(
            app,
            async_db_test,
            auth_config,
            sync_db_session=session_to_use,
            transaction_dependency=transaction_dependency,
        )
        created_apps.append((app, transaction_dependency))
        return client

    def _teardown() -> None:
        for app, transaction_dependency in created_apps:
            extra_dependencies = (
                [transaction_dependency] if transaction_dependency is not None else None
            )
            _clear_auth_overrides(app, extra_dependencies=extra_dependencies)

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


# ========================================
# Authentication Helper Functions
# ========================================


def get_auth_headers(token: str) -> dict[str, str]:
    """Generate authentication headers from an access token.

    Args:
        token: JWT access token string.

    Returns:
        Dictionary with Authorization header.

    Examples::

        token = "eyJ0eXAiOiJKV1QiLCJhbGc..."
        headers = get_auth_headers(token)
        # {"Authorization": "Bearer eyJ0eXAiOiJKV1QiLCJhbGc..."}

        response = client.get("/auth/me", headers=headers)
    """
    return {"Authorization": f"Bearer {token}"}


def create_test_user_with_role(
    client: TestClient,
    email: str = "test@example.com",
    password: str = "testpass123",
    role: Optional[str] = None,
    display_name: str = "Test User",
    avatar_url: Optional[str] = None,
    bio: Optional[str] = None,
) -> dict[str, Any]:
    """Create a test user and return login credentials with token.

    This helper function registers a new user, logs them in, and returns
    the user data along with the access token. This is useful for setting
    up authenticated test scenarios.

    Args:
        client: TestClient instance (typically auth_api_client).
        email: User email address.
        password: User password.
        role: User role (e.g., "admin", "user"). If None, uses default role.

    Returns:
        Dictionary containing:
        - user: User data (id, email, etc.)
        - access_token: JWT access token
        - token_type: Token type (always "bearer")

    Raises:
        AssertionError: If registration or login fails.

    Examples::

        def test_admin_access(auth_api_client):
            # Create admin user
            from fast_domain.auth.models import UserRole
            auth_data = create_test_user_with_role(
                auth_api_client,
                email="admin@example.com",
                role=UserRole.ADMIN
            )

            # Use token for authenticated requests
            response = authenticated_request(
                auth_api_client,
                "GET",
                "/admin/users",
                auth_data["access_token"]
            )
            assert response.status_code == 200
    """
    normalized_role = role.strip() if isinstance(role, str) else role

    if normalized_role in (None, "", "user"):
        register_response = client.post(
            "/auth/register",
            json={
                "email": email,
                "password": password,
                "display_name": display_name,
                "avatar_url": avatar_url,
                "bio": bio,
            }
        )

        assert register_response.status_code == 201, \
            f"Registration failed: {register_response.json()}"

        user_data = register_response.json()
    else:
        from anyio import run as run_async
        from repom.database import get_async_db_session

        from fast_domain.auth.manager import get_password_helper
        from fast_domain.auth.models import User

        async_override = client.app.dependency_overrides.get(get_async_db_session)
        if async_override is None:
            raise AssertionError("create_test_user_with_role requires get_async_db_session override for custom roles")

        async def _create_custom_role_user() -> dict[str, Any]:
            session_gen = async_override()
            session = await anext(session_gen)
            try:
                password_helper = get_password_helper()
                user = User(
                    email=email,
                    hashed_password=password_helper.hash(password),
                    role=normalized_role,
                    display_name=display_name.strip(),
                    avatar_url=avatar_url,
                    bio=bio.strip() if isinstance(bio, str) and bio.strip() else None,
                    is_active=True,
                    is_verified=True,
                    is_superuser=False,
                )
                session.add(user)
                await session.commit()
                await session.refresh(user)
                return {
                    "id": user.id,
                    "email": user.email,
                    "role": user.role,
                    "display_name": user.display_name,
                    "avatar_url": user.avatar_url,
                    "bio": user.bio,
                    "is_active": user.is_active,
                    "is_superuser": user.is_superuser,
                    "is_verified": user.is_verified,
                }
            finally:
                try:
                    await session_gen.aclose()
                except Exception:
                    pass

        user_data = run_async(_create_custom_role_user)

    # Login to get token
    try:
        from fast_domain.config import config
        login_endpoint = config.auth.login_endpoint
    except ImportError:
        # config が使えない場合はデフォルト値を使用
        login_endpoint = "/auth/login"

    login_response = client.post(
        login_endpoint,
        data={  # Note: OAuth2 expects form data, not JSON
            "username": email,
            "password": password,
        }
    )

    assert login_response.status_code == 200, \
        f"Login failed: {login_response.json()}"

    token_data = login_response.json()

    return {
        "user": user_data,
        "access_token": token_data["access_token"],
        "token_type": token_data["token_type"],
    }


def authenticated_request(
    client: TestClient,
    method: str,
    url: str,
    token: str,
    **kwargs: Any,
) -> Any:
    """Make an authenticated HTTP request with the provided token.

    This is a convenience wrapper around TestClient methods that automatically
    adds the Authorization header.

    Args:
        client: TestClient instance.
        method: HTTP method (GET, POST, PUT, DELETE, etc.).
        url: Request URL path.
        token: JWT access token.
        **kwargs: Additional arguments to pass to the request method
            (json, params, etc.).

    Returns:
        Response object from the request.

    Examples::

        def test_authenticated_endpoint(auth_api_client):
            # Get token
            auth_data = create_test_user_with_role(auth_api_client)
            token = auth_data["access_token"]

            # Make authenticated request
            response = authenticated_request(
                auth_api_client,
                "GET",
                "/auth/me",
                token
            )
            assert response.status_code == 200

            # With JSON body
            response = authenticated_request(
                auth_api_client,
                "POST",
                "/api/items",
                token,
                json={"name": "Test Item"}
            )
            assert response.status_code == 201
    """
    headers = kwargs.pop("headers", {})
    headers.update(get_auth_headers(token))

    request_method = getattr(client, method.lower())
    return request_method(url, headers=headers, **kwargs)


# =============================================================================
# Database Test User Creation Helpers
# =============================================================================


async def create_db_test_users(
    session: AsyncSession,
    count: int = 3,
    role: str = "user",
    password: str = "password123",
    email_prefix: str = "user",
    email_domain: str = "test.com",
) -> list:
    """Repository から参照可能なテストユーザーを作成

    この関数で作成されたユーザーは、Repository の db_test セッションから
    正しく参照できます。

    `create_test_user_with_role()` は API リクエスト経由でユーザーを作成するため、
    別のセッションで処理され、Repository からは参照できません。
    Repository から User を参照する必要がある場合は、この関数を使用してください。

    Args:
        session: 非同期DBセッション（async_db_test）
        count: 作成するユーザー数（デフォルト: 3）
        role: ユーザーロール（デフォルト: "user"）
        password: パスワード（デフォルト: "password123"）
        email_prefix: メールアドレスのプレフィックス（デフォルト: "user"）
        email_domain: メールアドレスのドメイン（デフォルト: "test.com"）

    Returns:
        作成されたユーザーのリスト（User モデルのインスタンス）

    Raises:
        ImportError: fast_domain.auth が利用できない場合

    Examples:
        基本的な使用方法::

            @pytest_asyncio.fixture
            async def test_users(async_db_test):
                '''Repository から参照可能な3人のテストユーザー'''
                return await create_db_test_users(async_db_test)

            @pytest.mark.asyncio
            async def test_user_relationship(test_users, db_test):
                '''User との関連をテスト'''
                from your_project.repositories import UserStatusRepository

                repo = UserStatusRepository(db_test)
                statuses = repo.find_with_user()

                # ✅ user が正しく取得できる
                for status in statuses:
                    assert status.user is not None
                    assert status.user.email.endswith("@test.com")

        カスタマイズ例::

            @pytest_asyncio.fixture
            async def admin_users(async_db_test):
                '''管理者ユーザー'''
                return await create_db_test_users(
                    async_db_test,
                    count=2,
                    role="admin",
                    email_prefix="admin"
                )

            @pytest_asyncio.fixture
            async def many_users(async_db_test):
                '''大量のユーザー'''
                return await create_db_test_users(
                    async_db_test,
                    count=100,
                    email_prefix="bulk_user"
                )

    Note:
        - API エンドポイントのテストには `create_test_user_with_role()` を使用
        - Repository から User 参照が必要な場合にこの関数を使用
        - 詳細は docs/guides/testing/README.md を参照

    See Also:
        - create_test_user_with_role: API テスト用のユーザー作成
        - authenticated_request: 認証付きリクエストの実行
    """
    try:
        from fast_domain.auth.manager import get_password_helper
        from fast_domain.auth.models import User
    except ImportError as exc:
        raise ImportError(
            "fast_domain.auth is required to use create_db_test_users(). "
            "Make sure authentication is enabled in your project."
        ) from exc

    password_helper = get_password_helper()
    users = []

    for i in range(1, count + 1):
        user = User(
            email=f"{email_prefix}{i}@{email_domain}",
            hashed_password=password_helper.hash(password),
            is_active=True,
            is_superuser=False,
            is_verified=True,
            role=role,
            display_name=f"{email_prefix}{i}",
            avatar_url=None,
            bio=None,
        )
        session.add(user)
        users.append(user)

    # DBに保存
    await session.commit()

    # オブジェクトをリフレッシュして、IDなどを取得
    for user in users:
        await session.refresh(user)

    return users


def create_db_test_users_sync(
    session: Session,
    count: int = 3,
    role: str = "user",
    password: str = "password123",
    email_prefix: str = "user",
    email_domain: str = "test.com",
) -> list:
    """Repository から参照可能なテストユーザーを作成（同期版）

    auth_client_factory と組み合わせて使用する場合はこの関数を使用してください。
    sync session でユーザーを作成するため、auth_client_factory の
    ビジネスロジック用セッション (db_test) と同一トランザクション内で動作します。

    Args:
        session: 同期DBセッション（db_test）
        count: 作成するユーザー数（デフォルト: 3）
        role: ユーザーロール（デフォルト: "user"）
        password: パスワード（デフォルト: "password123"）
        email_prefix: メールアドレスのプレフィックス（デフォルト: "user"）
        email_domain: メールアドレスのドメイン（デフォルト: "test.com"）

    Returns:
        作成されたユーザーのリスト（User モデルのインスタンス）

    Raises:
        ImportError: fast_domain.auth が利用できない場合

    Examples:
        基本的な使用方法（auth_client_factory と互換）::

            @pytest.fixture
            def test_users(db_test):
                '''auth_client_factory と互換性のあるテストユーザー'''
                return create_db_test_users_sync(db_test, count=3)

            def test_user_relationship(auth_api_client, test_users, sample_video):
                '''Sync session で全データを作成'''
                response = auth_api_client.get(
                    f"/videos/{sample_video.id}/user_statuses"
                )
                assert response.status_code == 200  # ✅ 正常動作

        カスタマイズ例::

            @pytest.fixture
            def admin_users(db_test):
                '''管理者ユーザー（sync）'''
                return create_db_test_users_sync(
                    db_test,
                    count=2,
                    role="admin",
                    email_prefix="admin"
                )

            @pytest.fixture
            def many_users(db_test):
                '''大量のユーザー（sync）'''
                return create_db_test_users_sync(
                    db_test,
                    count=100,
                    email_prefix="bulk_user"
                )

    Note:
        - **auth_client_factory と組み合わせる場合はこの関数を使用**
        - auth_client_factory_async と組み合わせる場合は create_db_test_users() を使用
        - 詳細は docs/guides/testing/README.md と docs/guides/testing/async_testing.md を参照

    See Also:
        - create_db_test_users: Async 版（auth_client_factory_async 用）
        - create_test_user_with_role: API テスト用のユーザー作成
    """
    try:
        from fast_domain.auth.manager import get_password_helper
        from fast_domain.auth.models import User
    except ImportError as exc:
        raise ImportError(
            "fast_domain.auth is required to use create_db_test_users_sync(). "
            "Make sure authentication is enabled in your project."
        ) from exc

    password_helper = get_password_helper()
    users = []

    for i in range(1, count + 1):
        user = User(
            email=f"{email_prefix}{i}@{email_domain}",
            hashed_password=password_helper.hash(password),
            is_active=True,
            is_superuser=False,
            is_verified=True,
            role=role,
            display_name=f"{email_prefix}{i}",
            avatar_url=None,
            bio=None,
        )
        session.add(user)
        users.append(user)

    # DBに保存（同期版）
    session.commit()

    # オブジェクトをリフレッシュして、IDなどを取得
    for user in users:
        session.refresh(user)

    return users
