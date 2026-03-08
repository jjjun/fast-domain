# Fast Domain Testing Guide - 基本的なテスト

> 📘 **このドキュメントは**: fast-domain でテストを書くための基本ガイドです  
> 📖 **関連ドキュメント**: [README](README.md) | [非同期テスト](async_testing.md) | [Repository Pattern A/B](../repository_pattern_guide.md)

---

## 📋 目次

1. [概要](#概要)
2. [最初のテスト](#最初のテスト)
3. [テストの階層構造](#テストの階層構造)
4. [Fixtures ガイド](#fixtures-ガイド)
5. [Factory ガイド](#factory-ガイド)
6. [ベストプラクティス](#ベストプラクティス)
7. [サンプルコード](#サンプルコード)
8. [よくある質問](#よくある質問)

---

## 概要

fast-domain は **repom** を基盤としたCRUDアプリケーションフレームワークです。

### テスト方針

- **Unit Tests**: Mock を使用した高速なロジックテスト
- **Integration Tests**: 実DBを使用した統合テスト（Transaction Rollback）
- **Test Data Management**: factory-boy による柔軟なテストデータ生成
- **Repository Pattern**: Pattern A（推奨）と Pattern B（非推奨）の両方をサポート

### 依存関係

- **repom**: Transaction Rollback パターン、BaseModel、Repository
- **factory-boy**: テストデータファクトリ
- **pytest**: テストフレームワーク

### Repository Pattern について

fast-domain は repom の BaseRepository Pattern A/B の両方をサポートします。

- **Pattern A（推奨）**: `__init__` なし、Generic から model を自動推論
- **Pattern B（非推奨）**: 明示的に `__init__` を定義

詳細は [Repository Pattern Guide](../repository_pattern_guide.md) を参照してください。

---

## 最初のテスト

### Unit Test（Mock使用）

```python
# tests/unit_tests/endpoints/test_endpoint_decorators.py
from unittest.mock import MagicMock
import pytest

@pytest.fixture
def mock_repository():
    """Mock repository for testing decorator logic"""
    repo = MagicMock()
    repo.create.return_value = {"id": 1, "name": "test"}
    return repo

def test_create_endpoint(mock_repository):
    """デコレータのロジックをテスト（DB不要）"""
    from fast_domain.decorators import create_endpoint
    
    @create_endpoint()
    def create_user(data, repository=None):
        return repository.create(data)
    
    result = create_user({"name": "test"}, repository=mock_repository)
    assert result["id"] == 1
```

### Integration Test（実DB使用）

```python
# tests/integration_tests/test_crud.py
def test_user_crud_operations(db_test):
    """実DBを使ってCRUD操作をテスト"""
    from tests.fixtures.test_models.user import User
    
    # Create
    user = User(name="Test User", email="test@example.com")
    db_test.add(user)
    db_test.commit()
    
    # Read
    found = db_test.query(User).filter_by(email="test@example.com").first()
    assert found.name == "Test User"
    
    # Update
    found.name = "Updated User"
    db_test.commit()
    assert found.name == "Updated User"
    
    # Delete
    db_test.delete(found)
    db_test.commit()
    assert db_test.query(User).count() == 0
```

---

## テストの階層構造

```
tests/
├── unit_tests/              # 単体テスト（Mock使用）
│   ├── test_config.py       # 設定ロジック
│   ├── endpoints/test_endpoint_decorators.py  # デコレータロジック
│   ├── test_routes.py       # ルーティング
│   └── test_model_auto_import.py
│
├── integration_tests/       # 統合テスト（実DB使用）
│   ├── test_app.py          # FastAPI統合
│   ├── test_crud_with_real_db.py  # CRUD動作
│   └── test_model_auto_import_integration.py
│
├── fixtures/
│   └── test_models/         # テスト用モデル定義
│       ├── user.py          # User モデル
│       └── product.py       # Product モデル
│
├── factories.py             # factory-boy ファクトリ
└── conftest.py              # pytest fixtures
```

### Unit Tests（単体テスト）

**目的:** 個々の関数やクラスのロジックを検証

**特徴:**
- Mock を使用してDB依存を排除
- 高速実行
- デコレータのロジック、エラーハンドリングを検証

**典型的な例:**
```python
# tests/unit_tests/endpoints/test_endpoint_decorators.py
def test_create_endpoint_with_unique_fields(mock_repository):
    """Mock を使ってデコレータのロジックをテスト"""
    mock_repository.create.return_value = {"id": 1, "name": "test"}
    
    @create_endpoint(unique_fields=["email"])
    def create_user(...):
        return repository.create(...)
```

### Integration Tests（統合テスト）

**目的:** コンポーネント間の統合動作を検証

**特徴:**
- 実DBを使用（SQLite in-memory）
- Transaction Rollback によるテスト分離
- repom との統合、CRUD操作の実際の動作を検証

**典型的な例:**
```python
# tests/integration_tests/test_crud_with_real_db.py
def test_user_crud_operations(db_test):
    """実DBを使ってCRUD操作をテスト"""
    from tests.fixtures.test_models.user import User
    
    # Create
    user = User(name="Test User", email="test@example.com")
    db_test.add(user)
    db_test.commit()
    
    # Read
    found = db_test.query(User).filter_by(email="test@example.com").first()
    assert found is not None
```

---

## Fixtures ガイド

fast-domain のテストでは、用途に応じて複数の fixtures を使い分けます。

### 基本的な Fixtures

#### 1. `db_test` (repom 提供)

**提供元:** `repom.testing.create_test_fixtures()`（`tests/conftest.py` で利用）

**用途:** 実DBを使う統合テスト

**特徴:**
- SQLite in-memory database
- Transaction Rollback パターン
- テスト終了後に自動的にロールバック
- テスト間でデータが残らない

**使用例:**
```python
def test_user_creation(db_test):
    """db_test を使った統合テスト"""
    from tests.fixtures.test_models.user import User
    
    user = User(name="Test", email="test@example.com")
    db_test.add(user)
    db_test.commit()
    
    assert user.id is not None
    # テスト終了後、このデータは自動的にロールバックされる
```

**注意点:**
- `db_test` は repom の機能に依存
- Transaction Rollback により、テスト終了後にデータは残らない
- `db_test.commit()` を呼ばないと変更が反映されない

#### FastAPI で `db_test` を共有する

FastAPI のエンドポイントで `Depends(get_db_session)` を使っている場合、
通常はリクエストごとに新しいセッションが生成されます。テストでは
同じ `db_test` セッションを共有するため、 `fast_domain.testing` の
ヘルパを利用してください。

```python
from fast_domain import create_app
from fast_domain.testing import create_test_client
from repom.session import get_db_session

def test_api(db_test):
    app = create_app(routers=[my_router])
    client = create_test_client(app, db_test)  # get_db_session が db_test に置き換わる

    response = client.get("/items/1")
    assert response.status_code == 200
```

複数の依存を上書きしたい場合や、カスタムのセッション依存を使う場合は
`session_dependency` を指定してください。

```python
client = create_test_client(app, db_test, session_dependency=get_custom_session)
```

pytest フィクスチャを使って簡潔に書くこともできます。

```python
def test_api(test_client_factory):
    app = create_app(routers=[my_router])
    client = test_client_factory(app)
    assert client.get("/items/1").status_code == 200
```

#### 2. `test_config` (fast-domain 提供)

**提供元:** `tests/conftest.py`

**用途:** fast-domain の設定が必要なテスト

**特徴:**
- テスト開始前に元の設定を保存
- テスト用設定を適用
- テスト終了後に元の設定を復元

**使用例:**
```python
def test_model_auto_import(test_config):
    """test_config を使った設定依存テスト"""
    # test_config が自動的に設定を変更
    assert test_config.model_locations == ["tests.fixtures.test_models"]
    
    # テスト終了後、元の設定に戻る
```

**注意点:**
- 設定の変更は自動的に行われる
- テスト終了後に自動的に復元される
- グローバルな config 状態を変更するため、並列実行には注意

#### 3. `mock_repository` (fast-domain 提供)

**提供元:** 各テストファイル内で定義（例: `tests/unit_tests/endpoints/test_endpoint_decorators.py`）

**用途:** Repository を Mock する単体テスト

**特徴:**
- MagicMock ベース
- DB依存を排除
- 高速実行

**使用例:**
```python
def test_decorator_logic(mock_repository):
    """Mock を使ったデコレータのロジックテスト"""
    mock_repository.create.return_value = {"id": 1}
    
    @create_endpoint()
    def create_item(repository, data):
        return repository.create(data)
    
    result = create_item(mock_repository, {"name": "test"})
    assert result["id"] == 1
```

### 認証テスト用 Fixtures

fast-domain は認証機能を持つテストのための専用 fixtures を提供しています。

#### `auth_client_factory` (fast-domain 提供)

**用途:** 複数の認証付きTestClientを作成する必要がある場合

**使用例:**
```python
def test_multiple_auth_clients(auth_client_factory):
    """複数の認証クライアントを使うテスト"""
    from fastapi import FastAPI
    from fast_domain.auth.routes import create_auth_router
    
    app = FastAPI()
    auth_router = create_auth_router()
    app.include_router(auth_router)
    
    client = auth_client_factory(app)
    
    response = client.post(
        "/auth/register",
        json={"email": "test@example.com", "password": "secure123"}
    )
    assert response.status_code == 201
```

#### `auth_api_client` (fast-domain 提供)

**用途:** 最も一般的な認証テストケース

**使用例:**
```python
def test_user_registration(auth_api_client):
    """ユーザー登録テスト"""
    response = auth_api_client.post(
        "/auth/register",
        json={
            "email": "newuser@example.com",
            "password": "SecurePass123!"
        }
    )
    assert response.status_code == 201
    assert "id" in response.json()

def test_protected_endpoint(auth_api_client):
    """認証が必要なエンドポイントのテスト"""
    from fast_domain.testing import (
        create_test_user_with_role,
        authenticated_request
    )
    
    # ユーザー作成とトークン取得
    auth_data = create_test_user_with_role(
        auth_api_client,
        email="user@example.com",
        password="password123",
        role="user"
    )
    
    # 認証付きリクエスト
    response = authenticated_request(
        auth_api_client,
        "GET",
        "/auth/me",
        auth_data["access_token"]
    )
    assert response.status_code == 200
    assert response.json()["email"] == "user@example.com"
```

#### 認証テスト用ヘルパー関数

**`get_auth_headers(token: str)`**
```python
from fast_domain.testing import get_auth_headers

headers = get_auth_headers("eyJ...")
# → {"Authorization": "Bearer eyJ..."}
```

**`create_test_user_with_role(client, email, password, role)`**
```python
from fast_domain.testing import create_test_user_with_role

auth_data = create_test_user_with_role(
    auth_api_client,
    email="admin@example.com",
    password="adminpass",
    role="admin"
)
# → {"access_token": "...", "token_type": "bearer"}
```

**`authenticated_request(client, method, url, token, **kwargs)`**
```python
from fast_domain.testing import authenticated_request

response = authenticated_request(
    auth_api_client,
    "GET",
    "/auth/me",
    auth_data["access_token"]
)
```

> 💡 **Async/Sync セッション管理について**: Async Repository を使う場合や、セッション管理の詳細は [非同期テスト](async_testing.md) を参照してください。

---

## Factory ガイド

### factory-boy の役割

**目的:** 柔軟で再利用可能なテストデータを生成

**利点:**
- Faker を使った多様なダミーデータ
- カスタマイズ可能
- 一貫性のあるテストデータ

### Factory の種類

```python
# tests/factories.py

class TaskFactory(factory.Factory):
    """Mock用ファクトリ（DBに保存しない）"""
    class Meta:
        model = dict
    
    @classmethod
    def build(cls, **kwargs):
        """インメモリでデータを生成"""
        return {
            'id': ...,
            'title': fake.sentence(),
            'description': fake.text(),
        }

class UserFactory(factory.Factory):
    """実DB用ファクトリ（DBに保存可能）"""
    class Meta:
        model = dict
    
    @classmethod
    def build(cls, **kwargs):
        """User モデル用データを生成"""
        return {
            'id': ...,
            'name': fake.name(),
            'email': fake.email(),
        }
```

### build() の使い方

**`build()`**: インメモリでデータを生成（DB保存なし）

**使用例:**
```python
def test_with_factory():
    """build() を使ったテスト"""
    # 1件生成
    user_data = UserFactory.build()
    
    # カスタムデータ
    user_data = UserFactory.build(name="Custom Name")
    
    # 複数件生成
    users = UserFactory.build_batch(10)
```

**注意点:**
- `build()` は辞書を返す（モデルインスタンスではない）
- DB保存が必要な場合は、手動で `db_test.add()` する

### build_batch() の使い方

**`build_batch(size)`**: 複数件のデータを一度に生成

**使用例:**
```python
def test_bulk_creation(db_test):
    """build_batch() を使った一括テスト"""
    from tests.fixtures.test_models.user import User
    
    # 10件のユーザーデータを生成
    users_data = UserFactory.build_batch(10)
    
    # User モデルに変換してDB保存
    users = [User(**data) for data in users_data]
    db_test.add_all(users)
    db_test.commit()
    
    assert db_test.query(User).count() == 10
```

### Factory のカスタマイズ

```python
def test_custom_factory_data():
    """ファクトリのカスタマイズ"""
    # 特定の値を指定
    user = UserFactory.build(
        name="Specific Name",
        email="specific@example.com"
    )
    
    # 指定した値が使われる
    assert user['name'] == "Specific Name"
    assert user['email'] == "specific@example.com"
```

---

## ベストプラクティス

### 1. いつ Mock を使うか？

**Mock を使うべき場合:**
- ✅ デコレータのロジックテスト
- ✅ エラーハンドリングのテスト
- ✅ 外部依存（API、メール送信など）がある場合
- ✅ 高速実行が必要な場合

**例:**
```python
# tests/unit_tests/endpoints/test_endpoint_decorators.py
def test_create_endpoint_error_handling(mock_repository):
    """Mock を使ってエラーハンドリングをテスト"""
    from sqlalchemy.exc import IntegrityError
    
    mock_repository.create.side_effect = IntegrityError(...)
    
    @create_endpoint(unique_fields=["email"])
    def create_user(repository, data):
        return repository.create(data)
    
    result = create_user(mock_repository, {"email": "test@example.com"})
    assert result.error is not None
```

### 2. いつ実DB を使うか？

**実DB を使うべき場合:**
- ✅ CRUD操作の実際の動作を検証
- ✅ Transaction の動作確認
- ✅ repom との統合テスト
- ✅ SQLAlchemy のクエリ動作を検証
- ✅ データベース制約（UNIQUE、FOREIGN KEY）のテスト

**例:**
```python
# tests/integration_tests/test_crud_with_real_db.py
def test_unique_constraint(db_test):
    """実DBを使って一意制約をテスト"""
    from tests.fixtures.test_models.user import User
    from sqlalchemy.exc import IntegrityError
    
    user1 = User(name="User", email="test@example.com")
    db_test.add(user1)
    db_test.commit()
    
    user2 = User(name="User2", email="test@example.com")
    db_test.add(user2)
    
    with pytest.raises(IntegrityError):
        db_test.commit()
```

### 3. Transaction Rollback の活用

**重要:** `db_test` を使うテストは自動的にロールバックされる

**メリット:**
- テスト間でデータが残らない
- テストの独立性が保証される
- テスト順序に依存しない

**検証例:**
```python
# tests/integration_tests/test_crud_with_real_db.py
class TestTransactionIsolation:
    def test_database_starts_empty(self, db_test):
        """テスト開始時はDBが空"""
        from tests.fixtures.test_models.user import User
        assert db_test.query(User).count() == 0
    
    def test_data_persists_within_test(self, db_test):
        """テスト内ではデータが存在"""
        from tests.fixtures.test_models.user import User
        user = User(name="Test", email="test@example.com")
        db_test.add(user)
        db_test.commit()
        assert db_test.query(User).count() == 1
    
    def test_previous_test_data_was_rolled_back(self, db_test):
        """前のテストのデータはロールバックされている"""
        from tests.fixtures.test_models.user import User
        assert db_test.query(User).count() == 0
```

### 4. Factory の効果的な使い方

**推奨パターン:**

```python
def test_with_factory_best_practice(db_test):
    """Factory のベストプラクティス"""
    from tests.fixtures.test_models.user import User
    
    # 1. Factory でデータ生成
    user_data = UserFactory.build()
    
    # 2. モデルに変換
    user = User(**user_data)
    
    # 3. DB保存
    db_test.add(user)
    db_test.commit()
    
    # 4. 検証
    assert user.id is not None
    assert user.name is not None
```

**複数件の場合:**
```python
def test_bulk_with_factory(db_test):
    """複数件のベストプラクティス"""
    from tests.fixtures.test_models.user import User
    
    # build_batch() で一括生成
    users_data = UserFactory.build_batch(5)
    users = [User(**data) for data in users_data]
    
    # add_all() で一括保存
    db_test.add_all(users)
    db_test.commit()
    
    assert db_test.query(User).count() == 5
```

---

## サンプルコード

### 1. シンプルな単体テスト

```python
# tests/unit_tests/test_simple.py
from unittest.mock import MagicMock
from fast_domain.decorators import create_endpoint

def test_simple_create():
    """シンプルな create のテスト"""
    mock_repo = MagicMock()
    mock_repo.create.return_value = {"id": 1, "name": "test"}
    
    @create_endpoint()
    def create_item(repository, data):
        return repository.create(data)
    
    result = create_item(mock_repo, {"name": "test"})
    
    assert result.value["id"] == 1
    mock_repo.create.assert_called_once()
```

### 2. シンプルな統合テスト

```python
# tests/integration_tests/test_simple.py
def test_simple_crud(db_test):
    """シンプルな CRUD テスト"""
    from tests.fixtures.test_models.user import User
    
    # Create
    user = User(name="Test User", email="test@example.com")
    db_test.add(user)
    db_test.commit()
    
    # Read
    found = db_test.query(User).filter_by(email="test@example.com").first()
    assert found.name == "Test User"
    
    # Update
    found.name = "Updated User"
    db_test.commit()
    
    # Delete
    db_test.delete(found)
    db_test.commit()
    
    # Verify
    assert db_test.query(User).count() == 0
```

### 3. Factory を使ったテスト

```python
# tests/integration_tests/test_with_factory.py
from tests.factories import UserFactory

def test_factory_usage(db_test):
    """Factory を使ったテスト"""
    from tests.fixtures.test_models.user import User
    
    # Factory でデータ生成
    user_data = UserFactory.build(name="Custom Name")
    
    # モデルに変換して保存
    user = User(**user_data)
    db_test.add(user)
    db_test.commit()
    
    # 検証
    assert user.name == "Custom Name"
    assert user.email is not None  # Faker が生成
```

### 4. エラーハンドリングのテスト

```python
# tests/unit_tests/test_error_handling.py
from unittest.mock import MagicMock
from sqlalchemy.exc import IntegrityError
from fast_domain.decorators import create_endpoint

def test_integrity_error_handling():
    """IntegrityError のハンドリングテスト"""
    mock_repo = MagicMock()
    mock_repo.create.side_effect = IntegrityError(
        "statement", "params", "orig"
    )
    
    @create_endpoint(unique_fields=["email"])
    def create_user(repository, data):
        return repository.create(data)
    
    result = create_user(mock_repo, {"email": "test@example.com"})
    
    assert result.error is not None
    assert "email" in result.error.lower()
```

### 5. 複雑なシナリオテスト

```python
# tests/integration_tests/test_complex_scenario.py
from tests.factories import UserFactory, ProductFactory

def test_complex_scenario(db_test):
    """複雑なシナリオのテスト"""
    from tests.fixtures.test_models.user import User
    from tests.fixtures.test_models.product import Product
    
    # 複数のユーザーを作成
    users_data = UserFactory.build_batch(3)
    users = [User(**data) for data in users_data]
    db_test.add_all(users)
    db_test.commit()
    
    # 複数の商品を作成
    products_data = ProductFactory.build_batch(5)
    products = [Product(**data) for data in products_data]
    db_test.add_all(products)
    db_test.commit()
    
    # 検証
    assert db_test.query(User).count() == 3
    assert db_test.query(Product).count() == 5
```

---

## よくある質問

### Q1: repom がない環境でもテストは動く？

**A:** いいえ。fast-domain のテストは repom に依存しています。

- `db_test` fixture は repom が提供
- Transaction Rollback パターンは repom の機能
- BaseModel、Repository も repom 由来

**対応:**
```bash
# repom は開発依存として必須
poetry install  # repom も自動的にインストールされる
```

### Q2: テスト後にDBはクリーンになる？

**A:** はい。`db_test` を使うテストは Transaction Rollback により自動的にロールバックされます。テスト間でデータが残ることはありません。

### Q3: Mock と実DB、どちらを使うべき？

**A:** テストの目的によって使い分けます。

| テスト目的 | 推奨 | 理由 |
|----------|------|------|
| デコレータのロジック | Mock | 高速、DB不要 |
| エラーハンドリング | Mock | エラーを簡単に再現 |
| CRUD操作の動作 | 実DB | 実際の動作を検証 |
| Transaction | 実DB | DB機能が必要 |
| 制約（UNIQUE等） | 実DB | DB機能が必要 |

### Q4: factory-boy の build() と create() の違いは？

**A:** fast-domain では `build()` のみ実装。辞書を返すので、DB保存には手動で `db_test.add()` を使用してください。

```python
user_data = UserFactory.build()
user = User(**user_data)
db_test.add(user)
db_test.commit()
```

### Q5: test_config fixture は何をするの？

**A:** fast-domain の設定を一時的に変更し、テスト終了後に自動的に復元します。`model_locations` などのテスト用設定が自動適用されます。

### Q6: カバレッジレポートはどこで見る？

**A:** `htmlcov/index.html` を開いてください。

```bash
# カバレッジ付きでテスト実行
poetry run pytest --cov

# HTMLレポートを開く
start htmlcov/index.html  # Windows
open htmlcov/index.html   # macOS
xdg-open htmlcov/index.html  # Linux
```

### Q7: 非同期テストはどう書く？

**A:** 詳細は [非同期テスト](async_testing.md) を参照してください。基本的には `@pytest.mark.asyncio` デコレータを使います。

```python
import pytest

@pytest.mark.asyncio
async def test_async_operation():
    """非同期テスト"""
    result = await some_async_function()
    assert result is not None
```

---

**関連ドキュメント:**
- [README](README.md) - 全体概要とナビゲーション
- [非同期テスト](async_testing.md) - Async/Sync セッション管理
- [repom Testing Guide](../../../submod/repom/docs/guides/testing/README.md) - Transaction Rollback の詳細
- [Decorators Guide](../decorators/README.md) - デコレータの使い方

---

**最終更新:** 2026-03-08  
**バージョン:** 2.0.0
