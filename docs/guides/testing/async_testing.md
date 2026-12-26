# Fast Domain Testing Guide - 非同期テスト

> 📘 **このドキュメントは**: Async/Sync セッション管理と、fixture・クライアントの組み合わせ方を解説します  
> 📖 **関連ドキュメント**: [README](README.md) | [基本的なテスト](basic_testing.md)

---

## 📋 目次

1. [Async/Sync セッション管理](#asyncsync-セッション管理)
2. [Fixture と factory](#fixture-と-factory)
3. [並列実行](#並列実行)
4. [この repo の非同期テスト](#この-repo-の非同期テスト)

---

## Async/Sync セッション管理

### 概要

fast-domain は async/sync の両方のテストパターンをサポートしています。
**どのヘルパー関数とフィクスチャを組み合わせるか**を正しく選択することが重要です。

下流プロジェクトでは `repom.testing.create_test_fixtures()` /
`create_async_test_fixtures()` から `db_test` / `async_db_test` を作成します。
`model_loader` はテストが使うすべてのモデルを import する必要があります。詳細な
`conftest.py` recipe は [Testing README](./README.md#database-fixtures-in-a-downstream-project) を
参照してください。fixture manager はテスト用 engine に bind され、ロード済みモデルの
テーブルを作成します。アプリケーション実行時にテーブルは作成されません。

fixture の rollback は、fixture の session を通した変更に適用されます。
fixture を `bind_global_manager=True` で作っている場合（この repo と Testing README の recipe は
そうしています）、`session` 引数を持たないデコレータ endpoint
（[Decorators README](../decorators/README.md) の「内部セッションモード」）の書き込みも、
対応する fixture を要求したテストでは rollback されます。
同期の endpoint には `db_test`、非同期の endpoint には `async_db_test` が対応します。
rollback される条件と、されない場合は
[Testing README の「Session-less decorator endpoints」](./README.md#session-less-decorator-endpoints) を
参照してください。

### 🎯 選択マトリックス

| Repository タイプ | ユーザー作成 | クライアントファクトリ | セッション |
|------------------|------------|---------------------|----------|
| **Sync Repository** | `await create_db_test_users(async_db_test)` | `auth_client_factory(app)` | auth: `async_db_test`; repository: `db_test` (sync) |
| **Async Repository** | `await create_db_test_users(async_db_test)` | `auth_client_factory(app)` | auth / repository: `async_db_test` |

> **注意**: auth ルートは常に `async_db_test` を使います。`create_db_test_users_sync()` で
> `db_test` に作ったユーザーは認証ルートから参照できないため、ログインが必要なユーザーは
> `await create_db_test_users(async_db_test)` で作成してください。`auth_api_client` は auth
> router だけを mount する fixture です。アプリケーションの他の route もテストする場合は、
> その router を含む app を用意し、`auth_client_factory(app)` を使います。

`auth_client_factory_async` と `auth_api_client_async` はこの repo の
`tests/conftest.py` にだけある repo-local fixture です。下流プロジェクトでは利用せず、
`fast_domain.testing` が提供する `auth_client_factory` / `auth_api_client` を使ってください。

### ✅ Sync Repository パターン（推奨）

**いつ使う:**
- 既存プロジェクトで Sync Repository を使用
- SQLAlchemy の同期APIを使用
- パフォーマンスが重要

**実装例:**

```python
# tests/conftest.py
import pytest
import pytest_asyncio

from fast_domain.testing import auth_client_factory

@pytest_asyncio.fixture
async def test_users(async_db_test):
    """Auth routes が使う async session でユーザーを作成"""
    from fast_domain.testing import create_db_test_users
    return await create_db_test_users(async_db_test, count=3)

@pytest.fixture
def sample_video(db_test):
    """Sync session で動画を作成"""
    video = AniVideoItemModel(title="Test Anime")
    db_test.add(video)
    db_test.commit()
    db_test.refresh(video)
    return video

# tests/conftest.py

@pytest.fixture
def test_app(auth_client_factory):
    from fastapi import FastAPI
    from fast_domain.auth.api.routes import create_auth_router
    from fast_domain.config import config
    from your_project.api import router

    config.auth.enable = True
    config.auth.allow_user_registration = True
    app = FastAPI()
    app.include_router(create_auth_router())
    app.include_router(router)
    return app

@pytest.fixture
def auth_client(auth_client_factory, test_app):
    return auth_client_factory(test_app)

# tests/test_api.py

@pytest.mark.asyncio
async def test_login_user_created_in_async_db(auth_client, test_users):
    """Sync app client でも async_db_test で作った auth user でログインできる"""
    from fast_domain.testing import authenticated_request

    user = test_users[0]
    login = auth_client.post(
        "/auth/login",
        data={"username": user.email, "password": "password123"},
    )
    assert login.status_code == 200

    response = authenticated_request(
        auth_client,
        "GET",
        "/auth/me",
        login.json()["access_token"],
    )
    assert response.status_code == 200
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

# tests/test_api.py

@pytest.mark.asyncio
async def test_login_user_created_in_async_db(auth_client, test_users):
    """Auth users と async repository data は async_db_test を使う"""
    from fast_domain.testing import authenticated_request

    user = test_users[0]
    login = auth_client.post(
        "/auth/login",
        data={"username": user.email, "password": "password123"},
    )
    assert login.status_code == 200

    response = authenticated_request(
        auth_client,
        "GET",
        "/auth/me",
        login.json()["access_token"],
    )
    assert response.status_code == 200
```

**利点:**
- ✅ 完全な async/await 統合
- ✅ モダンな FastAPI パターン
- ✅ Async Repository と完全互換

### ❌ 動作しない組み合わせ

**パターン1: Async session のデータを Sync Repository から読む**

```python
# ❌ Sync Repository は async_db_test のデータを参照できない
@pytest_asyncio.fixture
async def test_users(async_db_test):
    return await create_db_test_users(async_db_test)

def test_api(auth_client, test_users, sync_video):
    # auth_client_factory(app) は sync route に db_test を使う
    # test_users は async_db_test、sync_video は db_test にある
    response = auth_client.get(f"/videos/{sync_video.id}")
    # Sync Repository から async_db_test 内のユーザー行は読めない
```

Repository が読むデータは、その endpoint が使う DB session に作成してください。
認証ユーザー自体は `async_db_test` に作成し、sync business data は `db_test`、async
business data は `async_db_test` に作成します。

**パターン2: Sync で作成 + Async API（逆パターン）**

```python
# ❌ これも動作しない
@pytest.fixture
def test_users(db_test):
    return create_db_test_users_sync(db_test)  # sync で作成

def test_api(auth_api_client, test_users):
    # Auth routes は async_db_test を使う
    # test_users は db_test (sync) で作成
    # ❌ 作成したユーザーでログインできない
```

`auth_api_client` は auth router 専用です。アプリケーション route を含める場合は
`auth_client_factory(app)` を使います。

### 🔍 トラブルシューティング

#### 問題1: 404 Not Found エラー

**症状:**
```python
def test_api(auth_api_client, test_users):
    # auth_api_client は auth router のみを mount する
    response = auth_api_client.get("/videos/1")
    assert response.status_code == 200
    # AssertionError: assert 404 == 200
```

**原因:** `auth_api_client` には application route が mount されていません。application
route をテストするには、その router を含む app を作り、`auth_client_factory(app)` を使います。

**解決策:**

```python
# ✅ Auth user は async_db_test、sync route 用データは db_test に作成
@pytest_asyncio.fixture
async def test_users(async_db_test):
    return await create_db_test_users(async_db_test)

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

**原因:** 複数 engine/session を同時に使うテストで接続が競合している

**解決策:** auth user は `async_db_test` で作成し、テスト対象 endpoint の session に
合わせて business data を `db_test` または `async_db_test` に作成します。複数 session を
同じテストで使う場合は、先にデータを作成してから request を送り、session を同時に使わないでください。

```python
# Auth user は async_db_test、sync business data は db_test に作成
@pytest.fixture
def videos(db_test):
    videos = [VideoModel(...) for _ in range(3)]
    db_test.add_all(videos)
    db_test.commit()
    return videos
```

#### 問題3: フィクスチャ名の混乱

**症状:** どのフィクスチャを使うべきかわからない

**解決策:** 命名規則を統一

```python
# ✅ 認証に使うユーザーは async session で作成
@pytest_asyncio.fixture
async def test_users(async_db_test):
    return await create_db_test_users(async_db_test)
```

### 📋 決定フローチャート

```
プロジェクトで Repository を使っていますか？
├─ YES → Sync Repository ですか？
│   ├─ YES → auth users: create_db_test_users(async_db_test); repo data: db_test
│   └─ NO  → auth users and repo data: create_db_test_users(async_db_test) / async_db_test
└─ NO  → API テストのみ？
    └─ YES → ✅ create_test_user_with_role() + auth_api_client
```

### 📊 実装パターン比較

| パターン | ユーザー作成 | データ作成 | クライアント | セッション統一 |
|---------|------------|----------|------------|-------------|
| **Sync** | `create_db_test_users(async_db_test)` | `db_test.add()` | `auth_client_factory(app)` | auth / repository は別 session |
| **Async** | `create_db_test_users(async_db_test)` | `async_db_test.add()` | `auth_client_factory(app)` | ✅ async session |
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
   @pytest.fixture
   def test_users(db_test):
       return create_db_test_users_sync(db_test)

   # After（Sync Repository の場合も認証ユーザーは async session）
   @pytest_asyncio.fixture
   async def test_users(async_db_test):
       return await create_db_test_users(async_db_test)

   @pytest.fixture
   def sample_data(db_test):
       # Sync Repository が読む business data を作成
       ...
   ```

3. **テスト実行**
   ```bash
   uv run pytest tests/
   ```

4. **段階的修正**
   - 失敗したテストから順番に修正
   - 1ファイルずつ確認

### まとめ

- **Sync Repository**: 認証ユーザーは `create_db_test_users(async_db_test)`、business data は `db_test`
- **Async Repository**: 認証ユーザーと business data は `async_db_test`
- **API テストのみ**: `create_test_user_with_role()` + `auth_api_client`
- application routes の認証テストには `auth_client_factory(app)` を使う

---

## Fixture と factory

- fixture の使い分けは [基本的なテストの「fixture の使い分け」](basic_testing.md#fixture-の使い分け) を参照してください。
- factory は `tests/factories.py` にあります。使い方は
  [基本的なテストの「factory の使い方」](basic_testing.md#factory-の使い方) を参照してください。

---

## 並列実行

テストの並列実行には pytest-xdist を使います。pytest-xdist はこの repo の dev 依存に含まれています。
コマンドと、worker 数を決めるときの注意は
[Testing README の「Common Commands」](./README.md#common-commands) を参照してください。

---

## この repo の非同期テスト

- 認証を使うテストのほとんどは、`fast_domain.testing` の `auth_client_factory` か、それを使って作った
  client fixture を使います。`auth_client_factory` は `async_db_test` と `db_test` の両方を要求し、
  `get_user_db` と `get_async_db_session` を `async_db_test` に、`get_db_session` を `db_test` に
  差し替えます。
- `auth_client_factory_async` と `auth_api_client_async` は、`get_db_session` を差し替えない点が
  `auth_client_factory` と違います。この 2 つを使うテストファイルは
  `tests/integration_tests/test_auth_client_factory_async.py` だけです。
- `create_db_test_users()` で作ったユーザーがテストの終了時に rollback されることは、
  `tests/integration_tests/test_testing_user_helpers.py` の `TestSessionIsolation` が検証しています。
- `@pytest.mark.asyncio` は、この repo では必須ではありません。`pyproject.toml` が
  `asyncio_mode = "auto"` を設定しているためです。`strict` mode の下流プロジェクトでは付ける必要があります。

テストを実行するコマンドは [Testing README の「Common Commands」](./README.md#common-commands) を
参照してください。

---

**関連ドキュメント:**
- [README](README.md) - 全体概要とナビゲーション
- [基本的なテスト](basic_testing.md) - Fixtures、Factory の基本
- [Decorators README](../decorators/README.md) - デコレータの詳細
- `submod/repom/docs/guides/testing/README.md`（`submod/repom` が存在する場合） - Transaction Rollback の詳細
