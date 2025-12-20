import os
import sys
import pytest
import pytest_asyncio
from pathlib import Path
from repom.testing import create_test_fixtures, create_async_test_fixtures

# 環境変数を設定
os.environ['EXEC_ENV'] = 'test'


def pytest_configure(config):
    """pytest設定を実行前に適用"""
    # プロジェクトのルートディレクトリとsrcディレクトリをPythonパスに追加
    root = Path(__file__).resolve().parents[1]
    src_path = root / 'src'
    sys.path.insert(0, str(src_path))


# repom のテスティングフィクスチャを使用
# Transaction Rollback パターンで高速かつ分離されたテスト環境を提供

def load_test_models():
    """テスト用モデルをロード（User, Product）"""
    from tests.fixtures.test_models.user import User
    from tests.fixtures.test_models.product import Product


# 同期版（既存テスト用）
db_engine, db_test = create_test_fixtures(model_loader=load_test_models)

# async 版（FastAPI Users など async ライブラリ用）
async_db_engine, async_db_test = create_async_test_fixtures(model_loader=load_test_models)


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
        from repom.base_model import BaseModel
        # メタデータをクリア
        BaseModel.metadata.clear()
        # クラスレジストリもクリア（SQLAlchemy 2.0対応）
        if hasattr(BaseModel.registry, '_class_registry'):
            BaseModel.registry._class_registry.clear()
    except ImportError:
        pass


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
