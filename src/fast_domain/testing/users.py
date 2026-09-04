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

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

try:
    from sqlalchemy.ext.asyncio import AsyncSession
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "sqlalchemy[asyncio] is required for authenticated testing"
    ) from exc


SessionDependency = Callable[[], Generator[Session, None, None]]
AsyncSessionDependency = Callable[[], Generator[AsyncSession, None, None]]
GenericDependency = Callable[..., Any]



def create_test_user_with_role(
    client: TestClient,
    email: str = "test@example.com",
    password: str = "testpass123",
    role: Optional[str] = None,
    display_name: str = "Test User",
    avatar_url: Optional[str] = None,
    bio: Optional[str] = None,
    tenant: Optional[str] = None,
    base_path: Optional[str] = None,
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
        tenant: Tenant the account belongs to. If None, uses the client's
            configured ``config.auth.tenant`` (the default mount). A
            non-default tenant logs in through the ``config.auth.tenant_mounts``
            entry named by ``tenant`` when one is configured (or ``base_path``
            is given explicitly). When no mount serves this tenant, the
            account is created through the direct-insert path and
            ``access_token=None`` is returned, since there is no mount to log
            in through.
        base_path: Base path of the auth mount to register/login through.
            Defaults to the mount named by ``tenant`` (or ``config.auth.tenant``
            when ``tenant`` is None).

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

    try:
        from fast_domain.config import config
        default_tenant = config.auth.tenant
    except ImportError:
        config = None
        default_tenant = "default"

    from fast_domain.auth.normalization import normalize_tenant

    resolved_tenant = normalize_tenant(tenant) if tenant else default_tenant

    resolved_base_path: Optional[str]
    if base_path is not None:
        resolved_base_path = base_path
    elif config is None or resolved_tenant == normalize_tenant(default_tenant):
        resolved_base_path = config.auth.base_path if config is not None else "/auth"
    else:
        mount = config.auth.find_tenant_mount(resolved_tenant)
        # No mount serves this tenant: fall through to the direct-insert path
        # below and skip login, since there is no mount to log in through.
        resolved_base_path = mount.base_path if mount is not None else None

    use_register_path = resolved_base_path is not None and normalized_role in (None, "", "user")

    if use_register_path:
        register_response = client.post(
            f"{resolved_base_path}/register",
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
                    role=normalized_role or "user",
                    tenant=resolved_tenant,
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
                    "tenant": user.tenant,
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

    if resolved_base_path is None:
        # No mount serves this tenant, so there is no login endpoint to call.
        return {
            "user": user_data,
            "access_token": None,
            "token_type": None,
            "csrf_token": None,
        }

    login_response = client.post(
        f"{resolved_base_path}/login",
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
        "csrf_token": token_data.get("csrf_token"),
    }



async def create_db_test_users(
    session: AsyncSession,
    count: int = 3,
    role: str = "user",
    password: str = "password123",
    email_prefix: str = "user",
    email_domain: str = "test.com",
    tenant: Optional[str] = None,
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
        tenant: 所属テナント（デフォルト: None、config.auth.tenant を使用）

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

    from fast_domain.auth.normalization import normalize_tenant

    if tenant is None:
        from fast_domain.config import config

        resolved_tenant = normalize_tenant(config.auth.tenant)
    else:
        resolved_tenant = normalize_tenant(tenant)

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
            tenant=resolved_tenant,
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
    tenant: Optional[str] = None,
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
        tenant: 所属テナント（デフォルト: None、config.auth.tenant を使用）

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

    from fast_domain.auth.normalization import normalize_tenant

    if tenant is None:
        from fast_domain.config import config

        resolved_tenant = normalize_tenant(config.auth.tenant)
    else:
        resolved_tenant = normalize_tenant(tenant)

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
            tenant=resolved_tenant,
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
