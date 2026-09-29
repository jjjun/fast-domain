# Fast Domain Testing Guide - 非同期テスト

> 📘 **このドキュメントは**: Async/Sync セッション管理と高度なテストパターンを解説します  
> 📖 **関連ドキュメント**: [README](README.md) | [基本的なテスト](basic_testing.md)

---

## 📋 目次

1. [Async/Sync セッション管理](#asyncsync-セッション管理)
2. [高度な Fixtures パターン](#高度な-fixtures-パターン)
3. [高度な Factory パターン](#高度な-factory-パターン)
4. [高度な FAQ](#高度な-faq)

---

## Async/Sync セッション管理

### 概要

fast-domain は async/sync の両方のテストパターンをサポートしています。
**どのヘルパー関数とフィクスチャを組み合わせるか**を正しく選択することが重要です。

### 🎯 選択マトリックス

| Repository タイプ | ユーザー作成 | クライアントファクトリ | セッション |
|------------------|------------|---------------------|----------|
| **Sync Repository** | `create_db_test_users_sync()` | `auth_client_factory` | `db_test` (sync) |
| **Async Repository** | `create_db_test_users()` | `auth_client_factory_async` | `async_db_test` (async) |

> **注意**: `auth_client_factory_async` と `auth_api_client_async` は、この repo の
> `tests/conftest.py` にだけある repo-local fixture です。`fast_domain.testing` からは
> export されないため、下流プロジェクトでそのまま使うことはできません。必要な場合は
> `tests/conftest.py` の実装を参考に自プロジェクトの `conftest.py` で定義してください。
> `fast_domain.testing` が提供するのは `auth_client_factory` / `auth_api_client` です。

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
    # auth_client_factory_async は repo-local fixture（上の注意を参照）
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
   uv run pytest tests/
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

## 高度な Fixtures パターン

### カスタム Fixture の作成

複数のテストで共通するセットアップを fixture 化できます。

```python
# tests/conftest.py

@pytest.fixture
def complex_test_data(db_test):
    """複雑なテストデータセット"""
    # ユーザー作成
    users = [User(name=f"User {i}") for i in range(5)]
    db_test.add_all(users)
    
    # 関連データ作成
    products = [Product(name=f"Product {i}", user=users[i % 5]) 
                for i in range(20)]
    db_test.add_all(products)
    
    db_test.commit()
    
    return {
        "users": users,
        "products": products
    }

def test_with_complex_data(complex_test_data):
    """複雑なデータセットを使ったテスト"""
    assert len(complex_test_data["users"]) == 5
    assert len(complex_test_data["products"]) == 20
```

### Fixture の依存関係

Fixture は他の fixture に依存できます。

```python
@pytest.fixture
def base_user(db_test):
    """基本ユーザー"""
    user = User(name="Base User")
    db_test.add(user)
    db_test.commit()
    return user

@pytest.fixture
def admin_user(base_user, db_test):
    """管理者ユーザー（base_user に依存）"""
    base_user.is_admin = True
    db_test.commit()
    return base_user
```

---

## 高度な Factory パターン

### 継承を使った Factory

```python
class BaseUserFactory(factory.Factory):
    """ベースユーザーファクトリ"""
    class Meta:
        model = dict
    
    name = factory.Faker('name')
    email = factory.Faker('email')

class AdminUserFactory(BaseUserFactory):
    """管理者ユーザーファクトリ（BaseUserFactory を継承）"""
    is_admin = True
    role = "admin"

# 使用例
regular_user = BaseUserFactory.build()
admin_user = AdminUserFactory.build()
```

### Sequence を使った一意な値

```python
class UserFactory(factory.Factory):
    class Meta:
        model = dict
    
    id = factory.Sequence(lambda n: n + 1)
    email = factory.Sequence(lambda n: f"user{n}@example.com")
    
# 使用例
users = [UserFactory.build() for _ in range(3)]
# [{"id": 1, "email": "user0@example.com"},
#  {"id": 2, "email": "user1@example.com"},
#  {"id": 3, "email": "user2@example.com"}]
```

### 関連データの生成

```python
class ProductFactory(factory.Factory):
    class Meta:
        model = dict
    
    name = factory.Faker('word')
    user_id = factory.Sequence(lambda n: n % 5 + 1)  # 1-5 をループ

def test_products_with_users(db_test):
    """関連データを使ったテスト"""
    # ユーザー作成
    users = [User(id=i) for i in range(1, 6)]
    db_test.add_all(users)
    
    # 製品作成（user_id は 1-5 をループ）
    products_data = ProductFactory.build_batch(15)
    products = [Product(**data) for data in products_data]
    db_test.add_all(products)
    db_test.commit()
    
    # 各ユーザーが3つの製品を持つ
    for user in users:
        assert len(user.products) == 3
```

---

## 高度な FAQ

### Q1: 非同期テストでのパフォーマンス最適化は？

**A:** 以下の方法でパフォーマンスを改善できます：

1. **バッチ処理を使う**
```python
@pytest.mark.asyncio
async def test_bulk_insert(async_db_test):
    """バッチ挿入でパフォーマンス向上"""
    users = [User(name=f"User {i}") for i in range(1000)]
    async_db_test.add_all(users)
    await async_db_test.commit()
```

2. **セッションスコープの fixture を使う**
```python
@pytest_asyncio.fixture(scope="session")
async def global_test_data():
    """セッション全体で共有されるデータ"""
    # 一度だけ実行される重い初期化処理
    return await expensive_setup()
```

### Q2: テストデータのバージョン管理は？

**A:** Factory パラメータでバージョン管理できます：

```python
class UserFactoryV1(factory.Factory):
    """バージョン1のユーザー"""
    name = factory.Faker('name')

class UserFactoryV2(factory.Factory):
    """バージョン2のユーザー（新フィールド追加）"""
    name = factory.Faker('name')
    age = factory.Faker('pyint', min_value=18, max_value=80)
    
def test_migration_compatibility():
    """マイグレーション互換性テスト"""
    v1_user = UserFactoryV1.build()
    v2_user = UserFactoryV2.build()
    
    assert "age" not in v1_user  # V1 には age がない
    assert "age" in v2_user      # V2 には age がある
```

### Q3: 複数のデータベースでテストするには？

**A:** 複数の `db_test` fixture を定義します：

```python
@pytest.fixture
def postgres_db_test():
    """PostgreSQL 用テストDB"""
    # PostgreSQL セッション作成
    pass

@pytest.fixture
def mysql_db_test():
    """MySQL 用テストDB"""
    # MySQL セッション作成
    pass

def test_cross_database(postgres_db_test, mysql_db_test):
    """複数DBでのテスト"""
    # 両方のDBでテスト実行
    pass
```

### Q4: テストの並列実行は？

**A:** pytest-xdist を使って並列実行できます：

```bash
# インストール
uv add --group dev pytest-xdist

# 並列実行
uv run pytest -n auto  # CPU数に合わせて自動
uv run pytest -n 4     # 4プロセスで実行
```

**注意事項:**
- pytest-xdist はこの repo の dev 依存ではなく、この repo のテストスイートを
  並列実行した検証も行っていません。Transaction Rollback による分離が並列実行でも
  成り立つかは、導入する側で確認してください
- 共有リソース（ファイル、外部API）に注意

---

## 非同期認証・セッション統合テスト

### 概要

現在の fast-domain では、非同期テストの中心は
`auth_client_factory_async` と `async_db_test` の統合検証です。
`auth_client_factory_async` / `auth_api_client_async` はこの repo の
`tests/conftest.py` にある repo-local fixture です（`fast_domain.testing` からは
export されません）。

特に `tests/integration_tests/test_auth_client_factory_async.py` では、
以下を実データで検証しています。

- `create_db_test_users()` で作成したユーザーでログインできる
- `auth_api_client_async` で `/auth/me` にアクセスできる
- Transaction Rollback によりテスト間のデータが分離される

### テストパターン

`tests/integration_tests/test_auth_client_factory_async.py` の代表パターン：

```python
import pytest
import pytest_asyncio

from fast_domain.testing import create_db_test_users

class TestAuthClientFactoryAsync:
    @pytest_asyncio.fixture
    async def test_users(self, async_db_test):
        """Async session でユーザーを作成"""
        return await create_db_test_users(async_db_test, count=3)

    def test_login_with_async_factory(self, auth_api_client_async, test_users):
        user = test_users[0]
        response = auth_api_client_async.post(
            "/auth/login",
            data={"username": user.email, "password": "password123"},
        )
        assert response.status_code == 200
```

### Transaction Rollback のテスト

```python
class TestAuthClientFactoryAsyncTransactionIsolation:
    @pytest.mark.asyncio
    async def test_users_rollback_after_test(self, async_db_test):
        from fast_domain.auth.models import User
        from sqlalchemy import select

        result_before = await async_db_test.execute(select(User))
        assert len(result_before.scalars().all()) == 0

        await create_db_test_users(async_db_test, count=2)

        result_during = await async_db_test.execute(select(User))
        assert len(result_during.scalars().all()) == 2
```

### ポイント

1. **`pytest_asyncio.fixture`**: 非同期 fixture で test data を準備
2. **`auth_api_client_async`**: 認証付き TestClient を async セッションで統一
3. **`create_db_test_users()`**: async_db_test 内でユーザー作成
4. **`@pytest.mark.asyncio`**: この repo は `pyproject.toml` で `asyncio_mode = "auto"` のため
   必須ではない（付けても害はない）。`strict` mode の下流プロジェクトでは付与が必要

### 実行方法

```bash
# 非同期テストのみ実行
uv run pytest tests/integration_tests/test_auth_client_factory_async.py

# 全テスト実行（同期 + 非同期）
uv run pytest
```

---

**関連ドキュメント:**
- [README](README.md) - 全体概要とナビゲーション
- [基本的なテスト](basic_testing.md) - Fixtures、Factory の基本
- [Decorators README](../decorators/README.md) - デコレータの詳細
- `submod/repom/docs/guides/testing/README.md`（`submod/repom` が存在する場合） - Transaction Rollback の詳細

---

**最終更新:** 2026-03-08  
**バージョン:** 2.0.0

