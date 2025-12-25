# なぜ FastAPI Depends のバグを fast-domain で検出できなかったか？

**作成日**: 2025-12-25  
**Issue**: [repom-async-session-fastapi-depends-issue.md](https://github.com/mine-py/issues/active/repom-async-session-fastapi-depends-issue.md)  
**関連**: fast-domain + repom + FastAPI Users

---

## 📋 問題のサマリー

### 発生した問題

`repom.database.get_async_db_session()` を FastAPI の `Depends()` で使用すると、以下のエラーが発生：

```python
AttributeError: '_AsyncGeneratorContextManager' object has no attribute 'execute'
```

### 問題の原因

```python
# repom/database.py (修正前)
async def get_async_db_session():
    return _db_manager.get_async_session()  # ❌ context manager を返すだけ
```

FastAPI Depends は **async generator** を期待するが、**context manager** を返していた。

### 修正内容

```python
# repom/database.py (修正後)
async def get_async_db_session():
    async for session in _db_manager.get_async_session():
        yield session  # ✅ async generator として yield
```

---

## 🔍 なぜ fast-domain で検出できなかったか？

### 1. **テストで dependency_overrides を使用していた**

fast-domain のテストは、実際の `get_async_db_session()` を **呼び出していない**。

#### 証拠: tests/unit_tests/test_testing_utils.py

```python
@pytest.mark.asyncio
async def test_async_endpoint_uses_test_session(self, async_db_test):
    """Test async endpoint using get_async_db_session receives test session."""
    from repom.async_session import get_async_db_session
    
    # Create app with test router
    app = create_app(routers=[])
    
    # Create auth test client
    client = create_auth_test_client(app, async_db_test)  # ← ここで override
    
    # Make request
    response = client.get("/async-session-id")
```

#### create_auth_test_client の実装

```python
# fast_domain/testing.py
def create_auth_test_client(app, async_db_test):
    # dependency_overrides で置き換え
    app.dependency_overrides[get_async_db_session] = lambda: async_db_test
    #                                                 ^^^^^^^^^^^^^^^^^^^^^^^^
    #                                                 実際の関数を呼ばない！
```

**問題点**:
- ✅ `async_db_test` が正しく注入されることは確認できている
- ❌ `get_async_db_session()` 自体が正しく動作するかは **確認していない**

---

### 2. **実際の Depends() を経由したテストがない**

#### Auth 関連のテスト構造

```python
# src/fast_domain/auth/manager.py
async def get_user_db(
    session: AsyncSession = Depends(get_async_db_session)  # ← 実際に使われる場所
) -> AsyncGenerator[SQLAlchemyUserDatabase, None]:
    yield SQLAlchemyUserDatabase(session, User)
```

#### Integration テストの実態

```python
# tests/integration_tests/test_auth_client_factory_async.py
def test_register_with_async_factory(self, auth_api_client_async):
    """auth_api_client_async で登録できる"""
    response = auth_api_client_async.post(
        "/auth/register",
        json={"email": "new@test.com", "password": "password123"},
    )
    assert response.status_code == 201
```

**問題点**:
- `auth_api_client_async` は `dependency_overrides` を使用
- 実際の `get_async_db_session()` → `get_user_db()` の流れをテストしていない
- 登録、ログインは成功するが、それは **override のおかげ**

---

### 3. **FastAPI Users の内部エラーがテストで現れない**

#### FastAPI Users の動作

```python
# fastapi_users/router/auth.py (内部実装)
async def register(
    request: Request,
    user_create: schemas.UserCreate,
    user_manager: UserManager = Depends(get_user_manager),
):
    user = await user_manager.create(user_create, request=request)
    # ↓ ここで session.execute() が呼ばれる
```

#### テストでエラーが出ない理由

```python
# fast_domain のテストでは
app.dependency_overrides[get_async_db_session] = lambda: async_db_test
app.dependency_overrides[get_user_db] = lambda: SQLAlchemyUserDatabase(async_db_test, User)
#                                                 ^^^^^^^^^^^^^^^^^^^^^
#                                                 正しい AsyncSession を渡している
```

**問題点**:
- `get_async_db_session()` が context manager を返しても、
- `dependency_overrides` で直接 `async_db_test` を渡しているので、
- FastAPI Users は正常に動作する

---

## 🧪 テスト戦略の欠陥

### fast-domain のテスト構造

| テストタイプ | override 使用 | 実際の Depends 経由 | 検出可能か？ |
|------------|--------------|-------------------|------------|
| Unit Tests | ✅ はい | ❌ いいえ | ❌ 検出不可 |
| Integration Tests | ✅ はい | ❌ いいえ | ❌ 検出不可 |
| E2E Tests | ❌ なし | ✅ はい | ✅ 検出可能 |

**fast-domain には E2E テストがない！**

---

## 🎯 問題を検出するために必要だったテスト

### 必要だったテスト 1: Depends を直接テスト

```python
# tests/integration_tests/test_depends_actual.py (存在しない)
@pytest.mark.asyncio
async def test_get_async_db_session_works_with_fastapi_depends():
    """get_async_db_session() が FastAPI Depends で動作することを確認"""
    from fastapi import FastAPI, Depends
    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import AsyncSession
    from repom.database import get_async_db_session
    
    app = FastAPI()
    
    @app.get("/test")
    async def test_endpoint(
        session: AsyncSession = Depends(get_async_db_session)  # ← 実際に Depends を使う
    ):
        # session が AsyncSession であることを確認
        result = await session.execute(select(User))
        return {"count": len(result.scalars().all())}
    
    # dependency_overrides を使わない！
    client = TestClient(app)
    response = client.get("/test")
    
    assert response.status_code == 200
```

**このテストがあれば**:
- ✅ `get_async_db_session()` が context manager を返すエラーを検出
- ✅ `AttributeError: '_AsyncGeneratorContextManager' object has no attribute 'execute'` が発生

---

### 必要だったテスト 2: get_user_db を override なしでテスト

```python
# tests/integration_tests/test_auth_without_override.py (存在しない)
@pytest.mark.asyncio
async def test_register_without_dependency_override(db_test):
    """dependency_overrides を使わずに登録をテスト"""
    from fast_domain import create_app
    from fastapi.testclient import TestClient
    
    # dependency_overrides を使わない
    app = create_app()
    client = TestClient(app)
    
    response = client.post(
        "/auth/register",
        json={"email": "test@example.com", "password": "password123"},
    )
    
    assert response.status_code == 201
```

**このテストがあれば**:
- ✅ FastAPI Users が実際の `get_user_db()` を呼ぶ
- ✅ `get_user_db()` が `get_async_db_session()` を呼ぶ
- ✅ エラーが発生する

---

## 📊 fast-domain のテストカバレッジ分析

### カバレッジレポート

```
Name                                      Cover   Missing
-----------------------------------------------------------------------
src\fast_domain\auth\manager.py          84%     36-37, 83, 95, 120-121, 167-168
```

### Missing Lines の詳細

```python
# auth/manager.py (Line 36-37)
async def get_user_db(
    session: AsyncSession = Depends(get_async_db_session)  # ← この行がカバーされていない
) -> AsyncGenerator[SQLAlchemyUserDatabase, None]:
    yield SQLAlchemyUserDatabase(session, User)
```

**なぜカバーされていないか？**:
- `get_user_db` は `dependency_overrides` で置き換えられる
- 実際には **呼ばれていない**
- カバレッジは 84% だが、**重要な部分がテストされていない**

---

## 🔑 root cause まとめ

### 1. テスト戦略の問題

| 問題 | 説明 |
|-----|-----|
| **dependency_overrides に頼りすぎ** | 実際の依存関数を呼ばない |
| **E2E テストがない** | 本番環境に近い動作をテストしていない |
| **FastAPI Depends の動作を検証していない** | `Depends()` が正しく動作するか確認していない |

### 2. カバレッジの誤解

- ✅ カバレッジ 84% = 高い
- ❌ しかし、**重要な行がカバーされていない**
- ❌ `get_user_db()` の `Depends(get_async_db_session)` がテストされていない

### 3. repom 側のテスト不足

repom 自体も `get_async_db_session()` が FastAPI Depends で動作するかテストしていなかった。

---

## 💡 今後の改善策

### 1. E2E テストの追加

```python
# tests/e2e/test_auth_flow.py (新規作成)
@pytest.mark.e2e
def test_full_auth_flow_without_overrides():
    """dependency_overrides を使わずに完全な認証フローをテスト"""
    app = create_app()
    client = TestClient(app)
    
    # 1. Register
    response = client.post("/auth/register", json={...})
    assert response.status_code == 201
    
    # 2. Login
    response = client.post("/auth/login", data={...})
    assert response.status_code == 200
    
    # 3. Access protected endpoint
    token = response.json()["access_token"]
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
```

### 2. Depends の直接テスト

```python
# tests/integration_tests/test_depends_real_usage.py (新規作成)
@pytest.mark.asyncio
async def test_get_async_db_session_with_fastapi():
    """get_async_db_session() が FastAPI で正しく動作することを確認"""
    from fastapi import FastAPI, Depends
    from repom.database import get_async_db_session
    
    app = FastAPI()
    
    @app.get("/test")
    async def endpoint(session: AsyncSession = Depends(get_async_db_session)):
        # session.execute() が呼べることを確認
        await session.execute(select(User))
        return {"ok": True}
    
    # dependency_overrides なし
    client = TestClient(app)
    response = client.get("/test")
    assert response.status_code == 200
```

### 3. カバレッジの見直し

- ✅ カバレッジ率だけでなく、**どの行がカバーされているか** を確認
- ✅ `dependency_overrides` で置き換えられる関数は **カバーされていない** 可能性
- ✅ 重要な依存関数（`get_user_db`, `get_async_db_session`）を優先的にテスト

### 4. repom 側のテスト追加

repom 側でも FastAPI Depends の動作をテストする：

```python
# repom/tests/test_fastapi_integration.py (新規作成)
@pytest.mark.asyncio
async def test_get_async_db_session_yields_for_fastapi():
    """get_async_db_session() が FastAPI Depends で使えることを確認"""
    from fastapi import FastAPI, Depends
    from repom.database import get_async_db_session
    
    # 実際に Depends で使ってテスト
    ...
```

**repom 側では既に実装済み**:
```python
# repom/tests/unit_tests/test_async_database.py (Line 298-303)
async def test_get_async_db_session_yields_session(self):
    """get_async_db_session() should yield AsyncSession for FastAPI Depends"""
    
    async_gen = get_async_db_session()
    assert hasattr(async_gen, "__anext__")  # It's an async generator
    
    session = await async_gen.__anext__()
    assert isinstance(session, AsyncSession)
```

---

## 🎓 教訓

### 1. dependency_overrides の落とし穴

**メリット**:
- ✅ テストが速い
- ✅ 外部依存を分離できる
- ✅ テストが安定する

**デメリット**:
- ❌ 実際の依存関数が呼ばれない
- ❌ Depends の動作が検証されない
- ❌ 本番環境での動作が保証されない

**ベストプラクティス**:
- Unit Tests: `dependency_overrides` を使う
- Integration Tests: 一部は `dependency_overrides` なしでテスト
- E2E Tests: `dependency_overrides` を使わない

### 2. カバレッジの限界

- カバレッジ 80% でも、重要な行がカバーされていない可能性
- `dependency_overrides` で置き換えられる関数は要注意
- カバレッジレポートの **Missing** 行を確認する

### 3. ライブラリ統合のテスト

- FastAPI Users、SQLAlchemy、repom の統合テストが不足
- ライブラリの内部実装に依存する部分は特に注意
- 実際の使用方法（Depends）でテストする

---

## 📚 関連資料

### fast-domain
- [testing_guide.md](./testing_guide.md) - テスト戦略とベストプラクティス
- [migration_repom_database.md](./migration_repom_database.md) - repom 移行ガイド

### repom
- [Issue #015](../../submod/repom/docs/issue/completed/015_unify_database_api.md) - DatabaseManager 実装
- [test_async_database.py](../../submod/repom/tests/unit_tests/test_async_database.py) - FastAPI Depends のテスト

### 外部リソース
- [FastAPI Dependencies with yield](https://fastapi.tiangolo.com/tutorial/dependencies/dependencies-with-yield/)
- [FastAPI Users Documentation](https://fastapi-users.github.io/fastapi-users/)

---

## 💭 結論

### なぜ検出できなかったか？

1. ✅ **dependency_overrides に頼りすぎた**
   - 実際の `get_async_db_session()` を呼んでいない

2. ✅ **E2E テストがなかった**
   - 本番環境に近い動作をテストしていない

3. ✅ **FastAPI Depends の動作を検証していなかった**
   - `Depends()` が正しく動作するか確認していない

4. ✅ **カバレッジの見方が甘かった**
   - カバレッジ 84% でも重要な行がカバーされていない

5. ✅ **repom 側のテストも不足していた**
   - repom 自体が FastAPI Depends での動作をテストしていなかった

### 今後の改善

- 🎯 E2E テストの追加
- 🎯 dependency_overrides なしのテスト追加
- 🎯 FastAPI Depends の動作検証
- 🎯 カバレッジの詳細分析
- 🎯 repom との統合テスト強化

---

**最終更新**: 2025-12-25  
**作成者**: GitHub Copilot  
**レビュー**: fast-domain 開発チーム
