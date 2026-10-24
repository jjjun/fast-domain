"""Test user creation helpers: ``create_test_user_with_role``,
``create_db_test_users``, and ``create_db_test_users_sync``.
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
    sync_db_session: Optional[Session] = None,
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
            in through. The same applies to a mount with
            ``allow_password_login=False``, which has no login route.
        base_path: Base path of the auth mount to register/login through.
            Defaults to the mount named by ``tenant`` (or ``config.auth.tenant``
            when ``tenant`` is None).
        sync_db_session: Optional sync session for direct user creation. When
            provided, the user is inserted through this session before login.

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
    resolved_tenant, resolved_base_path = _resolve_login_base_path(tenant, base_path)

    use_register_path = (
        resolved_base_path is not None
        and normalized_role in (None, "", "user")
        and sync_db_session is None
        and _mount_allows_registration(resolved_base_path)
    )

    if use_register_path:
        user_data = _register_through_mount(
            client,
            resolved_base_path,
            email=email,
            password=password,
            display_name=display_name,
            avatar_url=avatar_url,
            bio=bio,
        )
    else:
        user_values = {
            "email": email,
            "password": password,
            "role": normalized_role,
            "tenant": resolved_tenant,
            "display_name": display_name,
            "avatar_url": avatar_url,
            "bio": bio,
        }
        if sync_db_session is not None:
            user_data = _insert_user_directly_sync(sync_db_session, **user_values)
        else:
            user_data = _insert_user_directly(client, **user_values)

    if resolved_base_path is None or not _mount_allows_password_login(resolved_base_path):
        # No mount serves this tenant, or the mount has no password login
        # route, so there is no login endpoint to call.
        return {
            "user": user_data,
            "access_token": None,
            "token_type": None,
            "csrf_token": None,
        }

    token_data = _login_through_mount(client, resolved_base_path, email=email, password=password)

    return {
        "user": user_data,
        "access_token": token_data["access_token"],
        "token_type": token_data["token_type"],
        "csrf_token": token_data.get("csrf_token"),
    }


def _mount_allows_registration(base_path: str) -> bool:
    """Return whether the auth mount at ``base_path`` allows registration."""
    from fast_domain.config import config

    mount = config.auth.resolve_mount_for_path(base_path)
    if mount is not None:
        return mount.allow_user_registration
    return config.auth.allow_user_registration


def _mount_allows_password_login(base_path: str) -> bool:
    """Return whether the auth mount at ``base_path`` mounts ``POST /login``."""
    from fast_domain.config import config

    mount = config.auth.resolve_mount_for_path(base_path)
    if mount is not None:
        return mount.allow_password_login
    return config.auth.allow_password_login


def _resolve_login_base_path(
    tenant: Optional[str],
    base_path: Optional[str],
) -> tuple[str, Optional[str]]:
    """Resolve the tenant and the base path to register/login through.

    Returns ``(resolved_tenant, resolved_base_path)``. ``resolved_base_path``
    is ``None`` when no mount serves ``resolved_tenant``, so the caller falls
    through to the direct-insert path and skips login.
    """
    try:
        from fast_domain.config import config
        default_tenant = config.auth.tenant
    except ImportError:
        config = None
        default_tenant = "default"

    from fast_domain.auth.normalization import normalize_tenant

    resolved_tenant = normalize_tenant(tenant) if tenant else default_tenant

    if base_path is not None:
        return resolved_tenant, base_path
    if config is None or resolved_tenant == normalize_tenant(default_tenant):
        return resolved_tenant, (config.auth.base_path if config is not None else "/auth")

    mount = config.auth.find_tenant_mount(resolved_tenant)
    return resolved_tenant, (mount.base_path if mount is not None else None)


def _register_through_mount(
    client: TestClient,
    base_path: str,
    *,
    email: str,
    password: str,
    display_name: str,
    avatar_url: Optional[str],
    bio: Optional[str],
) -> dict[str, Any]:
    """Register a user through the auth mount's ``/register`` endpoint."""
    register_response = client.post(
        f"{base_path}/register",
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

    return register_response.json()


def _insert_user_directly(
    client: TestClient,
    *,
    email: str,
    password: str,
    role: Optional[str],
    tenant: str,
    display_name: str,
    avatar_url: Optional[str],
    bio: Optional[str],
) -> dict[str, Any]:
    """Create a user directly in the DB, bypassing the register endpoint."""
    from anyio import run as run_async
    from repom.database import get_async_db_session

    async_override = client.app.dependency_overrides.get(get_async_db_session)
    if async_override is None:
        raise AssertionError(
            "create_test_user_with_role requires get_async_db_session override for direct user creation"
        )

    async def _create_custom_role_user() -> dict[str, Any]:
        session_gen = async_override()
        session = await anext(session_gen)
        try:
            user = _build_test_user(
                email=email,
                password=password,
                role=role,
                tenant=tenant,
                display_name=display_name,
                avatar_url=avatar_url,
                bio=bio,
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)
            return _test_user_data(user)
        finally:
            try:
                await session_gen.aclose()
            except Exception:
                pass

    return run_async(_create_custom_role_user)


def _insert_user_directly_sync(
    session: Session,
    *,
    email: str,
    password: str,
    role: Optional[str],
    tenant: str,
    display_name: str,
    avatar_url: Optional[str],
    bio: Optional[str],
) -> dict[str, Any]:
    """Create a user directly through a supplied synchronous DB session."""
    user = _build_test_user(
        email=email,
        password=password,
        role=role,
        tenant=tenant,
        display_name=display_name,
        avatar_url=avatar_url,
        bio=bio,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return _test_user_data(user)


def _build_test_user(
    *,
    email: str,
    password: str,
    role: Optional[str],
    tenant: str,
    display_name: str,
    avatar_url: Optional[str],
    bio: Optional[str],
) -> Any:
    from fast_domain.auth.manager import get_password_helper
    from fast_domain.auth.models import User
    from fast_domain.auth.normalization import normalize_email

    password_helper = get_password_helper()
    return User(
        email=normalize_email(email),
        hashed_password=password_helper.hash(password),
        role=role or "user",
        tenant=tenant,
        display_name=display_name.strip(),
        avatar_url=avatar_url,
        bio=bio.strip() if isinstance(bio, str) and bio.strip() else None,
        is_active=True,
        is_verified=True,
        is_superuser=False,
    )


def _test_user_data(user: Any) -> dict[str, Any]:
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


def _login_through_mount(
    client: TestClient,
    base_path: str,
    *,
    email: str,
    password: str,
) -> dict[str, Any]:
    """Log in through the auth mount and return the token response body."""
    login_response = client.post(
        f"{base_path}/login",
        data={  # Note: OAuth2 expects form data, not JSON
            "username": email,
            "password": password,
        }
    )

    assert login_response.status_code == 200, \
        f"Login failed: {login_response.json()}"

    return login_response.json()



async def create_db_test_users(
    session: AsyncSession,
    count: int = 3,
    role: str = "user",
    password: str = "password123",
    email_prefix: str = "user",
    email_domain: str = "test.com",
    tenant: Optional[str] = None,
) -> list:
    """非同期セッションにテストユーザーを作成

    認証ルートが使う async_db_test セッションにユーザーを作成します。
    db_test は別のデータベースなので、sync セッションを使う route からは
    このユーザーを参照できません。認証ルートでログインするユーザーは
    async_db_test に作成してください。

    Args:
        session: 非同期DBセッション（通常は async_db_test）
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
                return await create_db_test_users(async_db_test)

            def test_login_with_created_user(auth_api_client, test_users):
                user = test_users[0]
                response = auth_api_client.post(
                    "/auth/login",
                    data={"username": user.email, "password": "password123"},
                )
                assert response.status_code == 200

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
        - 認証ルートでログインするユーザーは async_db_test に作成
        - sync の db_test に作成したユーザーは認証ルートからログインできません
        - 詳細は docs/guides/testing/README.md を参照

    See Also:
        - create_db_test_users_sync: sync セッション用のユーザー作成
        - create_test_user_with_role: API 経由のユーザー登録とログイン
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

    from fast_domain.auth.normalization import normalize_email, normalize_tenant

    if tenant is None:
        from fast_domain.config import config

        resolved_tenant = normalize_tenant(config.auth.tenant)
    else:
        resolved_tenant = normalize_tenant(tenant)

    password_helper = get_password_helper()
    users = []

    for i in range(1, count + 1):
        user = User(
            email=normalize_email(f"{email_prefix}{i}@{email_domain}"),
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
    """sync セッションにテストユーザーを作成（同期版）

    sync の db_test セッションにユーザーを作成します。認証ルートは
    async_db_test を使うため、この関数で作成したユーザーはログインできません。
    認証ルートでログインするユーザーは、create_db_test_users() を
    async_db_test に対して使用してください。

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
        sync repository 用ユーザーの作成::

            @pytest.fixture
            def sync_users(db_test):
                return create_db_test_users_sync(db_test, count=3)

            def test_user_is_in_sync_session(db_test, sync_users):
                from fast_domain.auth.models import User

                user = sync_users[0]
                assert db_test.get(User, user.id) is user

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
        - 認証ルートでログインするユーザーの作成には使用しない
        - sync route 用のユーザーは db_test に、この関数で作成
        - 認証ルート用のユーザーは async_db_test に create_db_test_users() で作成
        - 詳細は docs/guides/testing/README.md と docs/guides/testing/async_testing.md を参照

    See Also:
        - create_db_test_users: Async 版（認証ルートでログインするユーザー用）
        - create_test_user_with_role: API 経由のユーザー登録とログイン
    """
    try:
        from fast_domain.auth.manager import get_password_helper
        from fast_domain.auth.models import User
    except ImportError as exc:
        raise ImportError(
            "fast_domain.auth is required to use create_db_test_users_sync(). "
            "Make sure authentication is enabled in your project."
        ) from exc

    from fast_domain.auth.normalization import normalize_email, normalize_tenant

    if tenant is None:
        from fast_domain.config import config

        resolved_tenant = normalize_tenant(config.auth.tenant)
    else:
        resolved_tenant = normalize_tenant(tenant)

    password_helper = get_password_helper()
    users = []

    for i in range(1, count + 1):
        user = User(
            email=normalize_email(f"{email_prefix}{i}@{email_domain}"),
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
