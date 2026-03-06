import os
import sys
import pytest
import pytest_asyncio
from pathlib import Path
from typing import Callable, Any, Optional
from repom.testing import create_test_fixtures, create_async_test_fixtures

# 環境変数を設定
os.environ['EXEC_ENV'] = 'test'


@pytest.fixture(scope="session", autouse=True)
def disable_arq_for_tests():
    """テスト環境で ARQ を無効化

    Note:
    - テスト環境では Redis が起動していることを想定しない
    - config_hook.py では `config.arq.enable = True` が設定されるが、
      テスト環境では ARQ 機能は不要
    - この fixture で `config.arq.enable = False` に上書きして、
      テスト中の Redis 接続タイムアウトエラーを防止
    """
    from fast_domain.config import config
    config.arq.enable = False

    yield


def pytest_configure(config):
    """pytest設定を実行前に適用"""
    # プロジェクトのルートディレクトリとsrcディレクトリをPythonパスに追加
    root = Path(__file__).resolve().parents[1]
    src_path = root / 'src'
    sys.path.insert(0, str(src_path))


# repom のテスティングフィクスチャを使用
# Transaction Rollback パターンで高速かつ分離されたテスト環境を提供

# =====================================================================
# Database Configuration (repom config に完全委任)
# =====================================================================
#
# repom の config.db_url が自動的に使用されます:
#   - exec_env == 'test' → sqlite:///:memory: (自動、高速)
#   - exec_env == 'dev'  → sqlite:///./data/repom/db.dev.sqlite3
#   - exec_env == 'prod' → sqlite:///./data/repom/db.sqlite3
#
# テスト環境の利点:
#   - 35倍速い（ファイルI/Oゼロ）
#   - "database is locked" エラーなし
#   - sync/async混在でも問題なし
#
# ファイルベースでテストしたい場合（レアケース）:
#   config_hook.py で設定:
#   ```python
#   def get_repom_config():
#       config = RepomConfig()
#       config.use_in_memory_db_for_tests = False
#       return config
#   ```
#
# =====================================================================


def load_test_models():
    """テスト用モデルをロード（User, Product, AuthUser）

    Note:
    - User, Product: tests.fixtures.test_models のダミーモデル
    - AuthUser: fast_domain.auth.models の実際の認証モデル

    AuthUser を含めることで、create_auth_test_client を手動で呼び出す
    テストでも auth_users テーブルが利用可能になります。

    設計上の注意:
    - 通常、auth モデルは create_app() 時に自動ロードされる
    - しかし、手動で create_auth_test_client を呼ぶ場合は明示的にロードが必要
    - 認証を使わないテストでも auth_users テーブルが作られるが、
      これは SQLite 制約の再現テストのために必要

    テストファイル内で定義されたモデルについて:
    - test_repository_pattern_a.py の TestItemModel のように、
      テストファイル内で直接定義されたモデルはここでインポートしない
    - それらはテスト実行時に自動的に登録される
    """
    from tests.fixtures.test_models.user import User  # noqa: F401
    from tests.fixtures.test_models.product import Product  # noqa: F401
    from fast_domain.auth.models import User as AuthUser  # noqa: F401


# 同期版（既存テスト用）
# repom config に完全委任（exec_env='test' → sqlite:///:memory:）
db_engine, db_test = create_test_fixtures(
    model_loader=load_test_models
)

# async 版（FastAPI Users など async ライブラリ用）
# repom config に完全委任（exec_env='test' → sqlite:///:memory:）
async_db_engine, async_db_test = create_async_test_fixtures(
    model_loader=load_test_models
)


@pytest.fixture(scope="session", autouse=True)
def setup_db_manager_tables():
    """_db_manager 用のテーブルを作成（internal session テスト向け）

    Note:
    - _db_manager は db_test とは別エンジンを使用する
    - in-memory DB でもテーブルが存在するよう、セッション開始時に作成する
    """
    from repom.database import _db_manager, Base

    # テスト用モデルをロード
    load_test_models()

    # _db_manager のエンジンでテーブル作成
    engine = _db_manager.get_sync_engine()
    Base.metadata.create_all(bind=engine)

    yield

    # テスト終了時にクリーンアップ
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(autouse=True, scope="session")
def setup_test_task_directory():
    """テスト環境用のタスクディレクトリを設定

    Note: 
    - テスト実行前に config.tasks.task_directory を設定
    - fast-domain 自体のテスト用タスクディレクトリを使用
    - 本番環境の config.py にはテスト設定を含めない
    """
    from fast_domain.config import config
    from pathlib import Path

    # fast-domain プロジェクトルートからのテスト用タスクディレクトリ
    _root = Path(__file__).parent.parent
    config.tasks.task_directory = str(_root / "tests" / "fixtures" / "invoke_tasks")
    config.tasks.recursive = False

    yield


@pytest.fixture(autouse=True, scope="function")
def reset_sqlalchemy_state():
    """各テスト後にSQLAlchemy状態を完全にリセット

    Note: これはfast-domain固有の要件。
    repomのcreate_test_fixtures()は基本的なTransaction Rollbackを提供するが、
    同じモデルを複数回インポートするテスト設計の場合は、
    追加でクラスレジストリのクリアが必要。

    警告の原因:
    - テスト実行順序によって同じモデル（User, Product）が複数回登録される
    - metadata.clear()だけではクラスレジストリまでクリアされない

    この対応により、SAWarning: "declarative base already contains a class"
    という警告が解消される。
    """
    yield
    try:
        from repom import BaseModel
        # メタデータをクリア
        BaseModel.metadata.clear()
        # クラスレジストリもクリア（SQLAlchemy 2.0対応）
        if hasattr(BaseModel.registry, '_class_registry'):
            BaseModel.registry._class_registry.clear()
    except ImportError:
        pass


@pytest.fixture(scope="session", autouse=True)
def setup_test_task_directory():
    """テスト環境用の invoke タスクディレクトリを設定（セッション全体で1回）

    fast-domain 自体のテスト実行時に、invoke タスクのデフォルトディレクトリを
    tests/fixtures/invoke_tasks に設定します。

    Note:
        - scope="session" により、全テスト実行前に1度だけ設定される
        - autouse=True により、明示的に指定しなくても自動実行される
        - config.tasks.task_directory が未設定の場合のみ設定される
    """
    from fast_domain.config import config

    if not config.tasks.task_directory:
        # fast-domain 自体のテスト用タスクディレクトリ
        root = Path(__file__).resolve().parents[1]
        config.tasks.task_directory = str(root / "tests" / "fixtures" / "invoke_tasks")
        config.tasks.recursive = False

    return config


@pytest.fixture
def test_config():
    """テスト用config設定（自動復元）

    このfixtureを使うことで、configの手動復元（try-finally）が不要になる。
    テスト実行後、自動的に元の設定に戻される。

    Usage:
        def test_something(test_config):
            test_config.model_locations = ['tests.fixtures.test_models']
            # ... テスト実行 ...
            # 自動的に元の設定に戻される

    Returns:
        FastDomainConfig: fast_domain.config.config インスタンス
    """
    from fast_domain.config import config

    # 現在の設定を保存
    original = {
        'model_locations': config.model_locations,
        'model_excluded_dirs': config.model_excluded_dirs,
        'allowed_package_prefixes': config.allowed_package_prefixes,
        'model_import_strict': config.model_import_strict,
    }

    # テスト用デフォルト設定を適用
    config.model_locations = ['tests.fixtures.test_models']
    config.model_excluded_dirs = {'__pycache__', '.git'}
    config.allowed_package_prefixes = {'tests.', 'fast_domain.'}
    config.model_import_strict = False

    yield config

    # テスト後に自動復元
    for key, value in original.items():
        setattr(config, key, value)


@pytest.fixture
def api_client(db_test):
    """API統合テスト用のTestClient

    fast_domain アプリケーションの TestClient を提供。
    db_test が自動的に override されます。

    Usage:
        def test_endpoint(api_client):
            response = api_client.get("/some/endpoint")
            assert response.status_code == 200
    """
    from fast_domain import app
    from fast_domain.testing import create_test_client

    # create_test_client を使って db_test override した TestClient を作成
    client = create_test_client(app, db_test)
    yield client

    # クリーンアップ（dependency overrides を削除）
    if hasattr(app, 'dependency_overrides'):
        app.dependency_overrides.clear()


# --- Authentication Test Fixtures ---


@pytest_asyncio.fixture
async def test_user(async_db_test):
    """テスト用標準ユーザー

    Email: test@test.com
    Password: testpass123
    Role: user

    Usage:
        async def test_something(test_user):
            assert test_user.email == "test@test.com"
            # パスワード: "testpass123" でログイン可能
    """
    from tests.factories import UserFactory

    user = UserFactory.with_password(
        password="testpass123",
        email="test@test.com",
        role="user",
        is_superuser=False,
    )
    async_db_test.add(user)
    await async_db_test.commit()
    await async_db_test.refresh(user)

    return user


@pytest_asyncio.fixture
async def admin_user(async_db_test):
    """テスト用管理者ユーザー

    Email: admin@test.com
    Password: adminpass123
    Role: admin

    Usage:
        async def test_admin_feature(admin_user):
            assert admin_user.role == "admin"
            # パスワード: "adminpass123" でログイン可能
    """
    from tests.factories import UserFactory

    user = UserFactory.with_password(
        password="adminpass123",
        email="admin@test.com",
        role="admin",
        is_superuser=True,
    )
    async_db_test.add(user)
    await async_db_test.commit()
    await async_db_test.refresh(user)

    return user


# --- Authenticated Client Fixtures ---


@pytest.fixture
def auth_client_factory(async_db_test, db_test):
    """認証付きTestClient factory

    testing.pyのauth_client_factoryをconftest.pyで再エクスポート。
    これにより全テストでauth_client_factoryが使用可能になる。

    sync/async混在環境をサポート: db_testを自動的に使用して、
    "database is locked"エラーを防止。

    Usage:
        def test_with_auth(auth_client_factory):
            from fast_domain import create_app, load_routers
            app = create_app(routers=load_routers())
            client = auth_client_factory(app)
            response = client.post("/auth/register", json={...})
    """
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from fast_domain.testing import create_auth_test_client, _clear_auth_overrides

    created_apps: list[FastAPI] = []

    def _factory(
        app: FastAPI,
        auth_config: Optional[dict[str, Any]] = None,
        sync_db_session: Optional[Any] = None,
    ) -> TestClient:
        # Use provided sync_db_session, or fall back to db_test
        session_to_use = sync_db_session if sync_db_session is not None else db_test
        client = create_auth_test_client(
            app,
            async_db_test,
            auth_config,
            sync_db_session=session_to_use
        )
        return client

    def _teardown() -> None:
        for app in created_apps:
            _clear_auth_overrides(app)

    try:
        yield _factory
    finally:
        _teardown()


@pytest.fixture
def auth_api_client(auth_client_factory):
    """認証付きデフォルトアプリクライアント

    fast_domainのデフォルトアプリに認証機能を有効化したTestClient。
    最も使用頻度の高いauth testing用fixture。

    Usage:
        def test_register(auth_api_client):
            response = auth_api_client.post(
                "/auth/register",
                json={"email": "test@example.com", "password": "pass123"}
            )
            assert response.status_code == 201

        def test_protected_endpoint(auth_api_client):
            from fast_domain.testing import create_test_user_with_role
            auth_data = create_test_user_with_role(auth_api_client)

            from fast_domain.testing import authenticated_request
            response = authenticated_request(
                auth_api_client,
                "GET",
                "/auth/users/me",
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
    from fast_domain.auth.routes import create_auth_router
    auth_router = create_auth_router()
    app.include_router(auth_router)

    return auth_client_factory(app)


@pytest.fixture
def auth_client_factory_async(async_db_test):
    """認証付きTestClient factory（Async専用）

    create_db_test_users() と組み合わせて使用する場合に使用します。
    ビジネスロジックも async_db_test を使用するため、
    同一トランザクション内で全データを管理できます。

    制限事項:
        - **Sync Repository は使用できません**（async のみ）
        - get_db_session は override されません
        - パフォーマンスが若干低下する可能性があります

    Usage:
        基本的な使用方法::

            @pytest_asyncio.fixture
            async def test_users(async_db_test):
                '''Async session でユーザーを作成'''
                return await create_db_test_users(async_db_test)

            @pytest.fixture
            def auth_api_client_async(auth_client_factory_async, test_app):
                return auth_client_factory_async(test_app)

            def test_api(auth_api_client_async, test_users):
                # ✅ 全て async_db_test で統一
                response = auth_api_client_async.get("/users")
                assert response.status_code == 200

        Sync Repository が必要な場合::

            # ❌ これは動作しません
            def test_with_sync_repo(auth_api_client_async):
                repo = UserRepository(db_test)  # ← db_test は使えない

            # ✅ 代わりに auth_client_factory + create_db_test_users_sync() を使用
            def test_with_sync_repo(auth_api_client):
                repo = UserRepository(db_test)  # ← 正常動作

    Note:
        - auth_client_factory (既存) + create_db_test_users_sync(): Sync Repository 用
        - auth_client_factory_async (新規) + create_db_test_users(): Async Repository 用
        - 詳細は docs/guides/testing_guide.md を参照

    See Also:
        - auth_client_factory: Sync Repository 用のファクトリ
        - create_db_test_users: Async 版ユーザー作成
        - create_db_test_users_sync: Sync 版ユーザー作成
    """
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from fast_domain.testing import create_auth_test_client, _clear_auth_overrides

    created_apps: list[FastAPI] = []

    def _factory(
        app: FastAPI,
        auth_config: Optional[dict[str, Any]] = None,
    ) -> TestClient:
        # ビジネスロジックも async_db_test を使う
        # sync_db_session=None → repom の get_db_session は使わない
        client = create_auth_test_client(
            app,
            async_db_test,
            auth_config,
            sync_db_session=None  # 重要: sync を使わない
        )
        created_apps.append(app)
        return client

    def _teardown() -> None:
        for app in created_apps:
            _clear_auth_overrides(app)

    try:
        yield _factory
    finally:
        _teardown()


@pytest.fixture
def auth_api_client_async(auth_client_factory_async):
    """認証付きデフォルトアプリクライアント（Async専用）

    create_db_test_users() と組み合わせて使用するための async 専用クライアント。

    Usage:
        @pytest_asyncio.fixture
        async def test_users(async_db_test):
            return await create_db_test_users(async_db_test)

        def test_api(auth_api_client_async, test_users):
            response = auth_api_client_async.get("/users")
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
    from fast_domain.auth.routes import create_auth_router
    auth_router = create_auth_router()
    app.include_router(auth_router)

    return auth_client_factory_async(app)


@pytest.fixture(scope="session", autouse=True)
def dual_auth_config():
    """Bearer + Cookie 両方を有効化した認証設定（セッション全体で1回）

    この fixture は autouse=True により、全テスト実行前に自動的に実行されます。
    認証バックエンドはモジュールインポート時に生成されるため、
    pytest セッション開始時に設定することで、以降のテストで有効になります。

    Note:
        - fast-domain v0.2.0+ では Bearer と Cookie がデフォルトで有効
        - このfixture は主にテスト用の Cookie 設定をカスタマイズするために使用
        - scope="session" により、全テスト実行前に1度だけ設定される
        - autouse=True により、明示的に指定しなくても自動実行される
    """
    from fast_domain.config import config

    # 認証を有効化
    config.auth.enable = True

    # Cookie 設定（テスト用のカスタマイズ）
    config.auth.cookie_name = "access_token"
    config.auth.cookie_secure = False  # HTTP でテスト可能に（本番では True）
    config.auth.cookie_httponly = True
    config.auth.cookie_samesite = "lax"

    # Note: enable_bearer と enable_cookie はデフォルトで True なので設定不要

    return config
