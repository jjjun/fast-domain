# Issue: Integrate Authenticated Test Client into testing.py

**作成日**: 2025-12-21  
**完了日**: 2025-12-21  
**状態**: Completed  
**優先度**: Medium  
**担当**: Completed

## 📋 背景・目的

### 現状の問題点
- **分散した認証テストクライアント**: `auth_enabled_client` が `test_auth_integration.py` にのみ存在
- **再利用困難**: 他のテストファイルで認証が必要な場合、同じコードを複製する必要がある
- **保守性の低下**: 認証ロジック変更時に複数箇所を修正する必要がある
- **一貫性の欠如**: 基本クライアント (`api_client`) と認証クライアントが別々の場所に定義

### 目的
fast-domain の公開テストユーティリティ (`src/fast_domain/testing.py`) に認証付きテストクライアントを統合し、すべてのテストで再利用可能にする。

### 期待される効果
- ✅ **一元管理**: 認証テストロジックが1箇所に集約
- ✅ **再利用性**: すべてのテストファイルで認証クライアントを使用可能
- ✅ **保守性向上**: 変更が1箇所で済む
- ✅ **一貫性**: 認証なし/認証ありのAPIが統一
- ✅ **発見しやすさ**: `testing.py` を見れば全機能がわかる

---

## 🔍 現状分析

### 既存のテストクライアント

#### 1. 基本クライアント (`testing.py`)
```python
# 同期DBセッション用
test_client_factory(db_test) → TestClient
api_client → TestClient (デフォルトアプリ)
```

**特徴:**
- repom の `db_test` (同期Session) を使用
- `get_db_session` dependency override
- シンプルな CRUD テストに適している

#### 2. 認証付きクライアント (`test_auth_integration.py`)
```python
# 非同期DBセッション用
auth_enabled_client(async_db_test) → TestClient
```

**特徴:**
- repom の `async_db_test` (AsyncSession) を使用
- `get_user_db` dependency override
- FastAPI Users (非同期) に対応
- 認証設定を毎回セットアップ
- テストファイル内でのみ利用可能

### 技術的制約
- **FastAPI Users は非同期必須**: `SQLAlchemyUserDatabase` は `AsyncSession` を要求
- **repom の2層構造**: 同期 (`db_test`) と非同期 (`async_db_test`) の両方をサポート
- **dependency_overrides**: FastAPI の依存性注入を活用

---

## 📝 実装計画

### Phase 1: testing.py に認証機能を追加

#### 1.1 関数追加: `create_auth_test_client()`
```python
def create_auth_test_client(
    app: FastAPI,
    async_db_session: AsyncSession,
    auth_config: Optional[dict] = None,
) -> TestClient:
    """認証付きTestClientを作成
    
    Args:
        app: FastAPI application
        async_db_session: Async test session (async_db_test)
        auth_config: 認証設定の上書き (secret_key, expire_minutes等)
    
    Returns:
        認証機能が有効なTestClient
    """
```

**実装内容:**
- `config.auth.enable = True` を設定
- `get_user_db` dependency override
- オプションで認証設定をカスタマイズ可能
- cleanup 処理を含む

#### 1.2 Fixture追加: `auth_client_factory`
```python
@pytest.fixture
def auth_client_factory(
    async_db_test: AsyncSession,
) -> Callable[[FastAPI, Optional[dict]], TestClient]:
    """認証付きTestClient factory
    
    複数の認証クライアントを作成する場合に使用。
    cleanup 処理を自動化。
    """
```

#### 1.3 Fixture追加: `auth_api_client`
```python
@pytest.fixture
def auth_api_client(async_db_test: AsyncSession, auth_client_factory):
    """認証付きデフォルトアプリクライアント
    
    fast_domain.app を使用した認証付きクライアント。
    最も使用頻度の高いケースをカバー。
    """
```

### Phase 2: ヘルパー関数の追加

#### 2.1 `create_test_user_with_role()`
```python
def create_test_user_with_role(
    client: TestClient,
    email: str = "test@example.com",
    password: str = "testpass123",
    role: UserRole = UserRole.USER,
) -> dict:
    """テストユーザーを作成してログイントークンを返す
    
    Returns:
        {
            "user": {...},
            "access_token": "...",
            "token_type": "bearer"
        }
    """
```

#### 2.2 `get_auth_headers()`
```python
def get_auth_headers(token: str) -> dict:
    """認証ヘッダーを生成
    
    Args:
        token: アクセストークン
    
    Returns:
        {"Authorization": "Bearer <token>"}
    """
```

#### 2.3 `authenticated_request()`
```python
def authenticated_request(
    client: TestClient,
    method: str,
    url: str,
    token: str,
    **kwargs
) -> Response:
    """認証ヘッダー付きリクエストを送信
    
    Example:
        response = authenticated_request(
            client, "GET", "/api/users/me", token
        )
    """
```

### Phase 3: 既存テストの移行

#### 3.1 `test_auth_integration.py` の書き換え
- `auth_enabled_client` fixture を削除
- `auth_api_client` を使用するように変更
- ヘルパー関数を活用してコードを簡潔化

**Before:**
```python
@pytest_asyncio.fixture(scope="function")
async def auth_enabled_client(async_db_test):
    from fast_domain.config import config
    from fast_domain import create_app, load_routers
    # ... 30行以上のセットアップコード ...
    yield client
    # cleanup
```

**After:**
```python
# fixtureは不要、auth_api_clientを直接使用
def test_register_user(auth_api_client):
    response = auth_api_client.post("/auth/register", ...)
```

#### 3.2 認証が必要な他のテストの対応
- CRUD操作で権限チェックが必要なテスト
- ロール階層のテスト
- など

### Phase 4: ドキュメント更新

#### 4.1 testing.py のdocstring更新
- 認証クライアントの使用例を追加
- ヘルパー関数の詳細説明
- 典型的なユースケース集

#### 4.2 テストガイド作成（オプション）
`docs/guides/testing_with_auth.md`:
- 認証付きテストの書き方
- ロール別テストの実装例
- トークン管理のベストプラクティス

---

## 🧪 テスト戦略

### 新規テストの追加

#### 1. `tests/unit_tests/test_testing_utils.py` に追加
```python
class TestAuthTestClient:
    """認証付きテストクライアントのテスト"""
    
    def test_create_auth_test_client_enables_auth(self):
        """認証が有効化されることを確認"""
    
    def test_auth_client_factory_creates_client(self):
        """factoryが正しくクライアントを作成"""
    
    def test_auth_api_client_uses_default_app(self):
        """デフォルトアプリが使用される"""
    
    def test_cleanup_clears_overrides(self):
        """cleanup時にoverrideがクリアされる"""

class TestAuthHelpers:
    """認証ヘルパー関数のテスト"""
    
    def test_create_test_user_with_role(self):
        """ロール指定でユーザー作成"""
    
    def test_get_auth_headers_format(self):
        """ヘッダー形式が正しい"""
    
    def test_authenticated_request_includes_token(self):
        """トークンが正しく含まれる"""
```

#### 2. 既存テストの動作確認
- `test_auth_integration.py` の全9テストが成功
- 他の統合テストに影響がないことを確認

### テスト実行
```bash
# 単体テスト（新規追加分）
poetry run pytest tests/unit_tests/test_testing_utils.py::TestAuthTestClient -v

# 統合テスト（移行後）
poetry run pytest tests/integration_tests/test_auth_integration.py -v

# 全テスト
poetry run pytest --no-cov
```

---

## 📚 ドキュメント更新

### 1. testing.py の Module Docstring
```python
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
    - create_test_user_with_role: Create user and get token
    - get_auth_headers: Generate auth headers
    - authenticated_request: Make authenticated HTTP request

Examples:
    Basic CRUD testing:
        def test_list_users(api_client):
            response = api_client.get("/users")
            assert response.status_code == 200
    
    Authenticated testing:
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
```

### 2. README.md の更新（オプション）
Testing セクションに認証テストの例を追加。

---

## ✅ 完了基準

### 必須要件
- [ ] `create_auth_test_client()` 関数の実装
- [ ] `auth_client_factory` fixture の実装
- [ ] `auth_api_client` fixture の実装
- [ ] 最低限のヘルパー関数実装（`get_auth_headers` など）
- [ ] `test_auth_integration.py` の移行完了
- [ ] 新規ユニットテスト追加（最低5テスト）
- [ ] 全テストが成功（149 passed, 1 skipped）
- [ ] testing.py のdocstring更新

### オプション要件
- [ ] `create_test_user_with_role()` の実装
- [ ] `authenticated_request()` の実装
- [ ] テストガイド (`docs/guides/testing_with_auth.md`) の作成
- [ ] 他のテストファイルでの活用例追加

### 品質基準
- [ ] カバレッジが65%以上を維持
- [ ] すべてのpublic関数にdocstringあり
- [ ] 型ヒント完備
- [ ] 既存テストに影響なし

---

## 🔗 関連ファイル

### 実装対象
- `src/fast_domain/testing.py` - メインの実装
- `tests/conftest.py` - async_db_test fixture の確認（修正不要）

### テスト対象
- `tests/unit_tests/test_testing_utils.py` - ユニットテスト追加
- `tests/integration_tests/test_auth_integration.py` - 移行対象

### ドキュメント対象
- `src/fast_domain/testing.py` - docstring更新
- `docs/guides/testing_with_auth.md` - 新規作成（オプション）

---

## 📅 実装スケジュール（目安）

### Day 1: Phase 1 - 基本機能実装
- [ ] `create_auth_test_client()` 実装
- [ ] `auth_client_factory` 実装
- [ ] `auth_api_client` 実装
- [ ] 基本的なユニットテスト追加

### Day 2: Phase 2 & 3 - ヘルパー＆移行
- [ ] ヘルパー関数実装
- [ ] `test_auth_integration.py` 移行
- [ ] テスト実行＆デバッグ

### Day 3: Phase 4 - ドキュメント＆完成
- [ ] docstring更新
- [ ] テストガイド作成（オプション）
- [ ] 全テスト実行
- [ ] レビュー＆コミット

---

## 🤔 検討事項

### 1. async_db_test の依存関係
- **問題**: `auth_api_client` は `async_db_test` を要求するが、全テストで利用可能か？
- **解決策**: conftest.py で `async_db_test` がグローバルに定義されているので問題なし

### 2. 認証設定のデフォルト値
- **問題**: テストごとに異なる認証設定が必要な場合は？
- **解決策**: `auth_config` パラメータで上書き可能にする

### 3. 既存テストへの影響
- **問題**: 既存の `api_client` を使用しているテストに影響は？
- **解決策**: 認証なしクライアントはそのまま維持、影響なし

### 4. ロール別クライアントの必要性
- **問題**: admin/user/guest 別にクライアントを作る？
- **解決策**: Phase 1では不要。必要なら Phase 2 でヘルパー関数として実装

---

## 🎯 成功指標

### 定量的指標
- [ ] テストコード削減: `test_auth_integration.py` が30行以上削減
- [ ] 再利用: 最低2つのテストファイルで `auth_api_client` を使用
- [ ] パフォーマンス: テスト実行時間が5秒以内を維持
- [ ] カバレッジ: 65%以上を維持（target: 70%）

### 定性的指標
- [ ] 可読性: 新しいテストコードが簡潔でわかりやすい
- [ ] 保守性: 認証ロジック変更時の修正箇所が1箇所
- [ ] 一貫性: 認証なし/ありのテストが同じパターンで書ける

---

## 📖 参考資料

### 内部ドキュメント
- [Testing Guide](../../guides/testing/README.md) - repom のテストパターン
- [Architecture Vision](../../guides/architecture_vision.md) - fast-domain の設計思想
- [FastAPI Users Integration](../../../src/fast_domain/auth/manager.py) - 認証実装

### 外部リソース
- [FastAPI Testing](https://fastapi.tiangolo.com/tutorial/testing/)
- [FastAPI Users Documentation](https://fastapi-users.github.io/fastapi-users/)
- [pytest fixtures](https://docs.pytest.org/en/stable/fixture.html)
- [repom async repository guide](../../../submod/repom/docs/guides/repository/async_repository_guide.md)

---

## 💡 Future Enhancements

実装後に検討する改善案:

1. **ロール別 Fixture**: `admin_client`, `user_client`, `guest_client`
2. **権限テストデコレータ**: `@require_role("admin")` のテストバージョン
3. **トークン管理**: テスト間でトークンをキャッシュして高速化
4. **マルチテナント対応**: 複数の認証コンテキストを同時にテスト

---

**最終更新**: 2025-12-21  
**次回レビュー**: 実装完了後
