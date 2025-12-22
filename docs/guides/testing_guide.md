# Fast Domain Testing Guide

## 📋 目次

1. [概要](#概要)
2. [テストの階層構造](#テストの階層構造)
3. [Fixtures ガイド](#fixtures-ガイド)
   - [基本的な Fixtures](#基本的な-fixtures)
   - [認証テスト用 Fixtures](#認証テスト用-fixtures)
4. [Factory ガイド](#factory-ガイド)
5. [ベストプラクティス](#ベストプラクティス)
6. [サンプルコード](#サンプルコード)
7. [よくある質問](#よくある質問)

---

## 概要

fast-domain は **repom** を基盤としたCRUDアプリケーションフレームワークです。テスト戦略も repom の機能を活用しています。

### テスト方針

- **Unit Tests**: Mock を使用した高速なロジックテスト
- **Integration Tests**: 実DBを使用した統合テスト（Transaction Rollback）
- **Test Data Management**: factory-boy による柔軟なテストデータ生成

### 依存関係

- **repom**: Transaction Rollback パターン、BaseModel、Repository
- **factory-boy**: テストデータファクトリ
- **pytest**: テストフレームワーク

---

## テストの階層構造

```
tests/
├── unit_tests/              # 単体テスト（Mock使用）
│   ├── test_config.py       # 設定ロジック
│   ├── test_decorators.py   # デコレータロジック（23テスト）
│   ├── test_routes.py       # ルーティング
│   └── test_model_auto_import.py
│
├── integration_tests/       # 統合テスト（実DB使用）
│   ├── test_app.py          # FastAPI統合
│   ├── test_crud_with_real_db.py  # CRUD動作（17テスト）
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
- 高速実行（全23テストが0.5秒未満）
- デコレータのロジック、エラーハンドリングを検証

**典型的な例:**
```python
# tests/unit_tests/test_decorators.py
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

**提供元:** `repom.utility.create_test_fixtures()`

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

### FastAPI で `db_test` を共有する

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
    assert test_config.model_locations == ["tests/fixtures/test_models"]
    
    # テスト終了後、元の設定に戻る
```

**注意点:**
- 設定の変更は自動的に行われる
- テスト終了後に自動的に復元される
- グローバルな config 状態を変更するため、並列実行には注意

#### 3. `session` (repom 提供)

**提供元:** `repom.utility.create_test_fixtures()`

**用途:** DB接続が必要なテスト

**特徴:**
- SQLAlchemy Session
- `db_test` の基盤

**使用例:**
```python
def test_with_session(session):
    """session を直接使うテスト"""
    # 通常は db_test を使うことを推奨
    result = session.query(User).all()
```

#### 4. `mock_repository` (fast-domain 提供)

**提供元:** `tests/conftest.py`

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

### 5. 認証テスト用 Fixtures

fast-domain は認証機能を持つテストのための専用 fixtures を提供しています。

#### `auth_client_factory` (fast-domain 提供)

**提供元:** `tests/conftest.py` / `src/fast_domain/testing.py`

**用途:** 複数の認証付きTestClientを作成する必要がある場合

**特徴:**
- 認証機能を有効化したTestClientを作成
- 非同期DBセッション（`async_db_test`）を使用
- FastAPI Users との統合
- dependency overrides の自動管理

**使用例:**
```python
def test_multiple_auth_clients(auth_client_factory):
    """複数の認証クライアントを使うテスト"""
    from fastapi import FastAPI
    from fast_domain.auth.routes import create_auth_router
    
    # カスタムアプリ用の認証クライアント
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

**提供元:** `tests/conftest.py` / `src/fast_domain/testing.py`

**用途:** 最も一般的な認証テストケース

**特徴:**
- デフォルトの認証アプリ用TestClient
- すぐに使える（設定不要）
- 認証エンドポイント（`/auth/*`）が利用可能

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

fast-domain は認証テストを簡単にするヘルパー関数を提供しています：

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

**完全な使用例:**
```python
def test_admin_access(auth_api_client):
    """管理者権限のテスト"""
    from fast_domain.testing import (
        create_test_user_with_role,
        authenticated_request
    )
    
    # 管理者ユーザー作成
    admin_data = create_test_user_with_role(
        auth_api_client,
        email="admin@test.com",
        password="adminpass123",
        role="admin"
    )
    
    # 管理者用エンドポイントにアクセス
    response = authenticated_request(
        auth_api_client,
        "GET",
        "/admin/users",  # 管理者のみアクセス可能
        admin_data["access_token"]
    )
    assert response.status_code == 200
```

#### Sync/Async混在環境での使用

**問題:** SQLiteでsync/asyncの両方のsessionを使用すると "database is locked" エラーが発生する

**解決策:** `sync_db_session`パラメータを使用して、両sessionが同じトランザクションを共有

```python
def test_mixed_session_example(auth_api_client, db_test, sample_data):
    """Sync/async混在環境のテスト例
    
    - sample_data: sync session (db_test) で作成
    - auth_api_client: async session を使用
    - 両方のsessionが同じトランザクションを共有するため問題なし
    """
    from fast_domain.testing import create_test_user_with_role, authenticated_request
    
    # sample_data は db_test (sync) で既に作成済み
    assert sample_data.id is not None
    
    # 認証処理は async session を使用
    auth_data = create_test_user_with_role(
        auth_api_client,
        email="user@example.com",
        password="password123",
        role="user"
    )
    
    # エンドポイント内部で sync session (get_db_session) が使われる場合でも、
    # auth_client_factory が db_test をオーバーライドしているため、
    # すべてのセッションが同じトランザクションを共有
    response = authenticated_request(
        auth_api_client,
        "GET",
        f"/data/{sample_data.id}",
        auth_data["access_token"]
    )
    assert response.status_code == 200
```

**カスタムsync sessionの使用:**
```python
def test_custom_sync_session(auth_client_factory, async_db_test, db_test):
    """カスタムsync sessionを指定する例"""
    from fastapi import FastAPI
    from fast_domain.auth.routes import create_auth_router
    
    app = FastAPI()
    auth_router = create_auth_router()
    app.include_router(auth_router)
    
    # 明示的にsync sessionを指定
    client = auth_client_factory(
        app,
        sync_db_session=db_test  # 明示的に指定
    )
    
    response = client.post("/auth/register", json={...})
    assert response.status_code == 201
```

**Note:** `auth_client_factory` と `auth_api_client` は、`db_test` が利用可能な場合、自動的にそれを使用します。ほとんどのケースでは明示的な指定は不要です。

---

## ⚠️ セッション管理の注意事項

### `create_test_user_with_role()` の制限

`create_test_user_with_role()` は **API リクエスト経由** でユーザーを作成します。
そのため、以下の制限があります：

**制限事項:**
- ✅ **API エンドポイントのテスト**: 問題なし（トークン取得が目的）
- ✅ **認証が必要なエンドポイント**: 問題なし（Authorization ヘッダーが必要）
- ❌ **Repository から User を参照**: 不可能（セッションが異なる）
- ❌ **User との関連モデル**: `user` が None になる
- ❌ **Eager loading (`joinedload(Model.user)`）**: 動作しない

**理由:**

API リクエストは専用のセッションで処理されるため、テストの `db_test` セッションからは「ユーザーが存在しない」ように見えます。

```python
# create_test_user_with_role() の内部動作
def create_test_user_with_role(client, email, password, role):
    # API リクエスト（別セッション）
    register_response = client.post("/auth/register", json={...})
    login_response = client.post("/auth/login", data={...})
    return login_response.json()
```

### ❌ 動作しない例

```python
def test_user_relationship_wrong(auth_api_client, db_test):
    """❌ この方法は動作しません"""
    from fast_domain.testing import create_test_user_with_role
    
    # API経由でユーザーを作成
    auth_data = create_test_user_with_role(
        auth_api_client,
        email="user1@example.com",
        password="password123",
        role="user"
    )
    
    # Repository から参照を試みる
    from your_project.repositories import UserStatusRepository
    repo = UserStatusRepository(db_test)
    
    # ❌ user が None になる！
    statuses = repo.find_with_user()
    for status in statuses:
        print(status.user)  # None！
        print(status.user.email)  # AttributeError!
```

**エラー例:**
```
AttributeError: 'NoneType' object has no attribute 'email'
```

**デバッグ結果:**
```python
# Repository から見ると...
print(f"Users in database: {len(repo.find_all())}")  # 0
# API セッションとは別なので、ユーザーが見えない
```

### ✅ 正しい実装方法：`create_db_test_users()`

Repository から User を参照する必要がある場合は、**`create_db_test_users()`** を使用してください。

**`create_db_test_users(session, count=3, role="user", password="password123")`**

この関数で作成されたユーザーは、Repository の `db_test` セッションから正しく参照できます。

```python
import pytest
import pytest_asyncio
from fast_domain.testing import create_db_test_users

@pytest_asyncio.fixture
async def test_users(async_db_test):
    """Repository から参照可能なテストユーザー
    
    この方法で作成されたユーザーは、Repository の db_test セッションから
    正しく参照できます。
    """
    return await create_db_test_users(async_db_test, count=3)


@pytest.mark.asyncio
async def test_user_relationship_correct(test_users, db_test):
    """✅ この方法は正しく動作します"""
    from your_project.repositories import UserStatusRepository
    
    # Repository から参照
    repo = UserStatusRepository(db_test)
    statuses = repo.find_with_user()
    
    # ✅ user が正しく取得できる
    for status in statuses:
        assert status.user is not None
        print(f"User: {status.user.email}")  # 正しく表示される
        assert status.user.email.endswith("@test.com")
```

### カスタマイズ例

プロジェクトのニーズに応じてカスタマイズできます：

```python
@pytest_asyncio.fixture
async def admin_user(async_db_test):
    """管理者ユーザー（1人）"""
    users = await create_db_test_users(
        async_db_test,
        count=1,
        role="admin",
        email_prefix="admin"
    )
    return users[0]  # 1人だけなのでリストから取り出す


@pytest_asyncio.fixture
async def many_users(async_db_test):
    """大量のユーザー"""
    return await create_db_test_users(
        async_db_test,
        count=100,
        email_prefix="bulk_user"
    )


@pytest_asyncio.fixture
async def users_with_statuses(async_db_test, test_users, sample_video):
    """視聴状態を持つユーザー（カスタム関連データ）"""
    from your_project.models import VideoUserStatus
    
    statuses = []
    for i, user in enumerate(test_users):
        status = VideoUserStatus(
            user_id=user.id,
            video_id=sample_video.id,
            status=["watching", "completed", "dropped"][i],
            rating=[None, 10, 7][i]
        )
        async_db_test.add(status)
        statuses.append(status)
    
    await async_db_test.commit()
    
    # オブジェクトをリフレッシュ
    for status in statuses:
        await async_db_test.refresh(status)
    
    return statuses
```

### 📊 使い分けガイド

| テストシナリオ | 使用するもの | 理由 |
|--------------|------------|------|
| API エンドポイントのテスト | `create_test_user_with_role()` | トークン取得が目的 |
| 認証が必要なエンドポイント | `create_test_user_with_role()` | Authorization ヘッダーが必要 |
| Repository から User を参照 | `create_db_test_users()` | セッションを共有 |
| User との関連モデルのテスト | `create_db_test_users()` | Eager loading が必要 |
| SNS機能（ユーザー情報表示） | `create_db_test_users()` | user.email などを表示 |
| 複数ユーザーのシナリオ | `create_db_test_users()` | カスタマイズ可能 |

### 判断フロー

```
テストで User データが必要？
  ↓
  Yes → Repository から参照する？
         ↓
         Yes → create_db_test_users() を使用 ✅
         ↓
         No → API だけで完結？
              ↓
              Yes → create_test_user_with_role() を使用 ✅
```

### 実例比較

#### ❌ 動作しない実装（mine-py の実際の問題）

```python
# tests/domains/anime/test_ani_video_user_status_api.py
def test_list_user_statuses_wrong(auth_api_client, multiple_users_with_statuses):
    """特定アニメに対する全ユーザーの視聴状態を取得"""
    # multiple_users_with_statuses が create_test_user_with_role() を使用
    response = auth_api_client.get("/ani/video/items/1/user_statuses")
    
    # ❌ user が None なのでエラー
    for item in response.json()["items"]:
        print(item["user"]["email"])  # AttributeError: 'NoneType' object has no attribute 'email'
```

**デバッグ出力:**
```
[DEBUG] Users in database: 0  # ← Repository から見えない
[DEBUG] Results: 3 items
  [0] id=1, user_id=1, user=None  # ← user が None
  [1] id=2, user_id=2, user=None
  [2] id=3, user_id=3, user=None
```

#### ✅ 正しい実装

```python
# tests/conftest.py
@pytest_asyncio.fixture
async def test_users_for_status(async_db_test):
    """視聴状態テスト用ユーザー"""
    return await create_db_test_users(async_db_test, count=3)


@pytest_asyncio.fixture
async def multiple_users_with_statuses(async_db_test, test_users_for_status, sample_video):
    """複数ユーザーの視聴状態"""
    from your_project.models import VideoUserStatus
    
    statuses = []
    for user in test_users_for_status:
        status = VideoUserStatus(
            user_id=user.id,
            video_id=sample_video.id,
            status="watching"
        )
        async_db_test.add(status)
        statuses.append(status)
    
    await async_db_test.commit()
    return statuses


# tests/domains/anime/test_ani_video_user_status_api.py
def test_list_user_statuses_correct(auth_api_client, multiple_users_with_statuses):
    """特定アニメに対する全ユーザーの視聴状態を取得"""
    response = auth_api_client.get("/ani/video/items/1/user_statuses")
    
    # ✅ 正しく動作
    assert response.status_code == 200
    for item in response.json()["items"]:
        assert "user" in item
        assert item["user"] is not None
        assert "email" in item["user"]
        assert item["user"]["email"].endswith("@test.com")
```

### まとめ

- **API テスト**: `create_test_user_with_role()` を使用（トークン取得）
- **Repository テスト**: `create_db_test_users()` を使用（User 参照）
- **セッション管理**: 同じセッション内で作成されたデータのみ参照可能
- **制限を理解**: それぞれのヘルパーの役割を理解して使い分ける

詳細は `src/fast_domain/testing.py` のドキュメントを参照してください。

---

## 📊 Async/Sync セッション使い分けガイド

### 概要

fast-domain は async/sync の両方のテストパターンをサポートしています。
**どのヘルパー関数とフィクスチャを組み合わせるか**を正しく選択することが重要です。

### 🎯 選択マトリックス

| Repository タイプ | ユーザー作成 | クライアントファクトリ | セッション |
|------------------|------------|---------------------|----------|
| **Sync Repository** | `create_db_test_users_sync()` | `auth_client_factory` | `db_test` (sync) |
| **Async Repository** | `create_db_test_users()` | `auth_client_factory_async` | `async_db_test` (async) |

### ✅ Sync Repository パターン（推奨）

**いつ使う:**
- 既存プロジェクトで Sync Repository を使用
- SQLAlchemy の同期APIを使用
- パフォーマンスが重要

**実装例:**

```python
# tests/conftest.py

@pytest.fixture
def test_users(db_test):
    """Sync session でユーザーを作成"""
    from fast_domain.testing import create_db_test_users_sync
    return create_db_test_users_sync(db_test, count=3)

@pytest.fixture
def sample_video(db_test, test_users):
    """Sync session で動画を作成"""
    video = AniVideoItemModel(title="Test Anime")
    db_test.add(video)
    db_test.commit()
    db_test.refresh(video)
    return video

# tests/test_api.py

def test_list_user_statuses(auth_api_client, test_users, sample_video):
    """✅ すべて db_test (sync) で統一 → 正常動作"""
    response = auth_api_client.get(
        f"/ani/video/items/{sample_video.id}/user_statuses"
    )
    assert response.status_code == 200  # ✅ 成功！
    
    data = response.json()
    assert len(data["items"]) > 0
    for item in data["items"]:
        assert item["user"] is not None
        assert item["user"]["email"].endswith("@test.com")
```

**利点:**
- ✅ Sync Repository と完全互換
- ✅ パフォーマンスが良い
- ✅ 既存コードを変更する必要がない

### ✅ Async Repository パターン

**いつ使う:**
- 新規プロジェクトで Async Repository を使用
- FastAPI の async/await を全面的に活用
- Async SQLAlchemy を使用

**実装例:**

```python
# tests/conftest.py

@pytest_asyncio.fixture
async def test_users(async_db_test):
    """Async session でユーザーを作成"""
    from fast_domain.testing import create_db_test_users
    return await create_db_test_users(async_db_test, count=3)

@pytest_asyncio.fixture
async def sample_video(async_db_test):
    """Async session で動画を作成"""
    video = AniVideoItemModel(title="Test Anime")
    async_db_test.add(video)
    await async_db_test.commit()
    await async_db_test.refresh(video)
    return video

@pytest.fixture
def auth_api_client_async(auth_client_factory_async, test_app):
    """Async 専用クライアント"""
    return auth_client_factory_async(test_app)

# tests/test_api.py

@pytest.mark.asyncio
async def test_list_user_statuses(auth_api_client_async, test_users, sample_video):
    """✅ すべて async_db_test で統一 → 正常動作"""
    response = auth_api_client_async.get(
        f"/ani/video/items/{sample_video.id}/user_statuses"
    )
    assert response.status_code == 200  # ✅ 成功！
```

**利点:**
- ✅ 完全な async/await 統合
- ✅ モダンな FastAPI パターン
- ✅ Async Repository と完全互換

### ❌ 動作しない組み合わせ

**パターン1: Async で作成 + Sync API**

```python
# ❌ これは動作しない
@pytest_asyncio.fixture
async def test_users(async_db_test):
    return await create_db_test_users(async_db_test)  # async で作成

def test_api(auth_api_client, test_users, sample_video):
    # auth_api_client は db_test (sync) を使う
    # test_users は async_db_test で作成
    response = auth_api_client.get(f"/videos/{sample_video.id}")
    # ❌ 404 Not Found - sample_video が見つからない！
```

**理由:** 異なるトランザクション = データが見えない

**パターン2: Sync で作成 + Async API（逆パターン）**

```python
# ❌ これも動作しない
@pytest.fixture
def test_users(db_test):
    return create_db_test_users_sync(db_test)  # sync で作成

def test_api(auth_api_client_async, test_users):
    # auth_api_client_async は async_db_test を使う
    # test_users は db_test (sync) で作成
    # ❌ 404 エラー
```

### 🔍 トラブルシューティング

#### 問題1: 404 Not Found エラー

**症状:**
```python
def test_api(auth_api_client, test_users, sample_video):
    response = auth_api_client.get(f"/videos/{sample_video.id}")
    assert response.status_code == 200
    # AssertionError: assert 404 == 200
```

**原因:** セッション不整合

**解決策:**

```python
# ✅ フィクスチャを sync に統一
@pytest.fixture
def test_users(db_test):
    return create_db_test_users_sync(db_test)

@pytest.fixture
def sample_video(db_test):
    video = VideoModel(...)
    db_test.add(video)
    db_test.commit()
    db_test.refresh(video)
    return video
```

#### 問題2: "database is locked" エラー

**症状:**
```
sqlalchemy.exc.OperationalError: (sqlite3.OperationalError) database is locked
```

**原因:** 同じテスト内で async と sync を混在

**解決策:** どちらか一方に統一する

```python
# ✅ すべて sync に統一
@pytest.fixture
def all_data(db_test):
    users = create_db_test_users_sync(db_test)
    videos = [VideoModel(...) for _ in range(3)]
    db_test.add_all(videos)
    db_test.commit()
    return {"users": users, "videos": videos}
```

#### 問題3: フィクスチャ名の混乱

**症状:** どのフィクスチャを使うべきかわからない

**解決策:** 命名規則を統一

```python
# ✅ 推奨される命名
@pytest.fixture
def test_users_sync(db_test):
    """Sync 用（明示的）"""
    return create_db_test_users_sync(db_test)

@pytest_asyncio.fixture
async def test_users_async(async_db_test):
    """Async 用（明示的）"""
    return await create_db_test_users(async_db_test)

# または
@pytest.fixture
def test_users(db_test):
    """デフォルトは sync"""
    return create_db_test_users_sync(db_test)
```

### 📋 決定フローチャート

```
プロジェクトで Repository を使っていますか？
├─ YES → Sync Repository ですか？
│   ├─ YES → ✅ create_db_test_users_sync() + auth_client_factory
│   └─ NO  → ✅ create_db_test_users() + auth_client_factory_async
└─ NO  → API テストのみ？
    └─ YES → ✅ create_test_user_with_role() + auth_api_client
```

### 📊 実装パターン比較

| パターン | ユーザー作成 | データ作成 | クライアント | セッション統一 |
|---------|------------|----------|------------|-------------|
| **Sync** | `create_db_test_users_sync()` | `db_test.add()` | `auth_client_factory` | ✅ すべて sync |
| **Async** | `create_db_test_users()` | `async_db_test.add()` | `auth_client_factory_async` | ✅ すべて async |
| **API Only** | `create_test_user_with_role()` | - | `auth_api_client` | ✅ API 経由 |

### 🎯 推奨される移行手順

**既存プロジェクトの場合:**

1. **現状確認**
   ```bash
   # Repository が sync か async か確認
   grep -r "class.*Repository" your_project/
   ```

2. **フィクスチャ修正**
   ```python
   # Before
   @pytest_asyncio.fixture
   async def test_users(async_db_test):
       return await create_db_test_users(async_db_test)
   
   # After（Sync Repository の場合）
   @pytest.fixture
   def test_users(db_test):
       return create_db_test_users_sync(db_test)
   ```

3. **テスト実行**
   ```bash
   poetry run pytest tests/ -v
   ```

4. **段階的修正**
   - 失敗したテストから順番に修正
   - 1ファイルずつ確認

### まとめ

- **Sync Repository**: `create_db_test_users_sync()` + `auth_client_factory`
- **Async Repository**: `create_db_test_users()` + `auth_client_factory_async`
- **API テストのみ**: `create_test_user_with_role()` + `auth_api_client`
- **混在は禁止**: 同じテスト内で async/sync を混ぜない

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
- ✅ Repository の動作を制御したい場合

**例:**
```python
# tests/unit_tests/test_decorators.py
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

### 5. Test Config の注意点

**注意:** `test_config` は自動的に設定を変更する

```python
def test_with_config(test_config):
    """test_config の動作を理解する"""
    # test_config は自動的に設定済み
    assert test_config.model_locations == ["tests/fixtures/test_models"]
    
    # 設定を参照するだけで、変更しない
    # テスト終了後に自動的に元に戻る
```

**並列実行の注意:**
- `test_config` はグローバルな config を変更
- 並列実行では競合が発生する可能性
- 現在は単一プロセスでの実行を推奨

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
    
    # フィルタリング
    expensive_products = db_test.query(Product).filter(
        Product.price > 500
    ).all()
    assert len(expensive_products) >= 0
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

**A:** はい。`db_test` を使うテストは自動的にロールバックされます。

**仕組み:**
```python
# conftest.py
@pytest.fixture
def db_test(session):
    """Transaction Rollback fixture"""
    transaction = session.begin_nested()
    yield session
    transaction.rollback()  # 自動的にロールバック
```

**検証:**
```python
def test_rollback_verification(db_test):
    """ロールバックの検証"""
    from tests.fixtures.test_models.user import User
    
    # テスト開始時は空
    assert db_test.query(User).count() == 0
    
    # データを追加
    user = User(name="Test", email="test@example.com")
    db_test.add(user)
    db_test.commit()
    
    # テスト内では存在
    assert db_test.query(User).count() == 1
    
    # 次のテストでは自動的に0に戻る
```

### Q3: Mock と実DB、どちらを使うべき？

**A:** テストの目的によって使い分けます。

| テスト目的 | 推奨 | 理由 |
|----------|------|------|
| デコレータのロジック | Mock | 高速、DB不要 |
| エラーハンドリング | Mock | エラーを簡単に再現 |
| CRUD操作の動作 | 実DB | 実際の動作を検証 |
| Transaction | 実DB | DB機能が必要 |
| 制約（UNIQUE等） | 実DB | DB機能が必要 |

**推奨:**
- デコレータのロジック → `test_decorators.py`（Mock）
- CRUD操作の動作 → `test_crud_with_real_db.py`（実DB）

### Q4: factory-boy の build() と create() の違いは？

**A:** fast-domain では `build()` のみを実装しています。

**理由:**
- fast-domain の Factory は辞書を返す
- `create()` は通常 DB保存を行うが、実装していない
- DB保存が必要な場合は手動で `db_test.add()` を使う

**パターン:**
```python
# build() を使ったパターン
user_data = UserFactory.build()
user = User(**user_data)
db_test.add(user)
db_test.commit()
```

### Q5: test_config fixture は何をするの？

**A:** fast-domain の設定を一時的に変更します。

**動作:**
1. テスト開始前に元の設定を保存
2. テスト用設定を適用（`model_locations` など）
3. テスト終了後に元の設定を復元

**使用例:**
```python
def test_with_config(test_config):
    """test_config の使用例"""
    # 自動的に設定が変更されている
    assert test_config.model_locations == ["tests/fixtures/test_models"]
    
    # テスト終了後、元の設定に戻る
```

### Q6: pytest のマーカーは使える？

**A:** はい。pyproject.toml で設定されています。

```toml
[tool.pytest.ini_options]
markers = [
    "run_benchmark: Run the benchmark"
]
```

**使用例:**
```python
@pytest.mark.run_benchmark
def test_performance():
    """ベンチマークテスト"""
    pass
```

### Q7: カバレッジレポートはどこで見る？

**A:** `htmlcov/index.html` で確認できます。

```bash
# テスト実行（カバレッジ付き）
poetry run pytest

# カバレッジレポートを開く
# Windows
start htmlcov/index.html

# macOS
open htmlcov/index.html

# Linux
xdg-open htmlcov/index.html
```

**現在のカバレッジ:**
- 全体: 65%
- decorators.py: 95%
- schemas.py: 100%
- config.py: 92%

### Q8: テストを並列実行できる？

**A:** 可能ですが、`test_config` を使うテストは注意が必要です。

**理由:**
- `test_config` はグローバルな config を変更
- 並列実行では競合が発生する可能性

**推奨:**
```bash
# 単一プロセスでの実行
poetry run pytest

# 並列実行（注意）
poetry run pytest -n auto  # pytest-xdist が必要
```

### Q9: 新しいモデルのテストを追加するには？

**A:** 以下の手順で追加します。

1. **テスト用モデルを作成:**
   ```python
   # tests/fixtures/test_models/article.py
   from repom import BaseModel
   from sqlalchemy import Column, Integer, String, Text
   
   class Article(BaseModel):
       __tablename__ = "articles"
       id = Column(Integer, primary_key=True)
       title = Column(String(200), nullable=False)
       content = Column(Text)
   ```

2. **Factory を追加:**
   ```python
   # tests/factories.py
   class ArticleFactory(factory.Factory):
       class Meta:
           model = dict
       
       @classmethod
       def build(cls, **kwargs):
           if not hasattr(cls, '_id_counter'):
               cls._id_counter = 0
           cls._id_counter += 1
           
           return {
               'id': kwargs.get('id', cls._id_counter),
               'title': kwargs.get('title', fake.sentence()),
               'content': kwargs.get('content', fake.text()),
           }
   ```

3. **テストを追加:**
   ```python
   # tests/integration_tests/test_crud_with_real_db.py
   class TestArticleCRUD:
       def test_create_article(self, db_test):
           from tests.fixtures.test_models.article import Article
           from tests.factories import ArticleFactory
           
           article_data = ArticleFactory.build()
           article = Article(**article_data)
           db_test.add(article)
           db_test.commit()
           
           assert article.id is not None
   ```

### Q10: テストの実行速度を改善するには？

**A:** 以下の方法があります。

1. **単体テストのみ実行:**
   ```bash
   poetry run pytest tests/unit_tests/ -v
   ```

2. **特定のテストファイルのみ:**
   ```bash
   poetry run pytest tests/unit_tests/test_decorators.py -v
   ```

3. **特定のテスト関数のみ:**
   ```bash
   poetry run pytest tests/unit_tests/test_decorators.py::test_create_endpoint -v
   ```

4. **カバレッジを無効化:**
   ```bash
   poetry run pytest --no-cov
   ```

5. **失敗時に即座に停止:**
   ```bash
   poetry run pytest -x  # 最初の失敗で停止
   poetry run pytest --maxfail=3  # 3回失敗で停止
   ```

---

## 関連ドキュメント

- [repom Testing Guide](../../submod/repom/docs/guides/testing_guide.md) - Transaction Rollback パターンの詳細
- [Decorators Guide](./decorators/README.md) - デコレータの使い方
- [factory-boy Documentation](https://factoryboy.readthedocs.io/) - factory-boy の公式ドキュメント
- [pytest Documentation](https://docs.pytest.org/) - pytest の公式ドキュメント

---

## まとめ

### テスト戦略の全体像

1. **Unit Tests（単体テスト）**
   - Mock を使用
   - デコレータのロジックを検証
   - 高速実行

2. **Integration Tests（統合テスト）**
   - 実DBを使用
   - CRUD操作の動作を検証
   - Transaction Rollback で分離

3. **Test Data Management**
   - factory-boy で柔軟なデータ生成
   - build() でインメモリ生成
   - build_batch() で一括生成

### 推奨フロー

```
新機能追加
    ↓
デコレータのロジックテスト（Mock）
    ↓
CRUD操作の統合テスト（実DB）
    ↓
Factory でテストデータ生成
    ↓
全テスト実行
    ↓
カバレッジ確認
```

### テスト品質の指標

- **テスト数**: 67テスト（単体50 + 統合17）
- **カバレッジ**: 65%以上
- **実行時間**: 2秒以内
- **成功率**: 100%

---

**最終更新:** 2025-11-18  
**バージョン:** 1.0.0
