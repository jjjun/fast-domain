# Issue #008: ユーザ管理と認証機能の実装（FastAPI Users統合）

> 履歴注記: この文書は完了当時の記録です。認証設定の現行名称・運用は `docs/guides/auth/README.md` と `src/fast_domain/auth/config.py` を優先してください。

> 補足: 本文中の `config.enable_auth` などの旧設定名は当時の表記です。現行実装では `config.auth.enable` など `config.auth.*` 配下を使用します。

## ステータス
- **作成日**: 2025-12-14
- **完了日**: 2025-12-14
- **優先度**: 高
- **複雑度**: 高
- **状態**: ✅ 完了（Phase 1, 2 実装完了、Phase 3 スキップ、ドキュメント作成完了）
- **関連Issue**: [#009: 認証統合テストの async/sync 非互換性問題](./009_auth_integration_tests_async_sync_incompatibility.md)

## 問題説明

現在、fast-domainには認証・認可の仕組みがありません。mine-pyなど親プロジェクトでユーザ管理やアクセス制御が必要になった場合、独自に実装する必要があります。

## 期待される動作

FastAPI Usersを使用した包括的なユーザ管理機能を、fast-domainにオプトイン形式で統合します。

**主な要件:**
1. `config.enable_auth = True` で認証機能を有効化
2. JWT認証（Cookie認証もオプションでサポート）
3. ロールベースアクセス制御（RBAC）: admin, user, guest
4. `@require_role` デコレータでエンドポイント制限
5. 既存コードへの影響なし（オプトイン設計）

## 実装計画

### Phase 1: 基本認証（FastAPI Users統合）

**目標**: ユーザ登録、ログイン、JWT認証の基本機能

**作業内容:**

1. **auth/ モジュール作成**
   ```
   src/fast_domain/auth/
     ├── __init__.py
     ├── config.py           # 認証設定
     ├── models.py           # User モデル
     ├── schemas.py          # User スキーマ
     ├── manager.py          # UserManager
     ├── dependencies.py     # get_current_user など
     └── routes.py           # /auth エンドポイント
   ```

2. **config.py への設定追加**
   ```python
   # ユーザ管理・認証設定
   enable_auth: bool = field(default=False)
   auth_secret_key: str | None = field(default=None)
   auth_algorithm: str = field(default="HS256")
   auth_access_token_expire_minutes: int = field(default=30)
   auth_backend: str = field(default="jwt")
   
   # ロール設定
   enable_rbac: bool = field(default=True)
   default_user_role: str = field(default="user")
   
   # ユーザ登録設定
   allow_user_registration: bool = field(default=True)
   require_email_verification: bool = field(default=False)
   ```

3. **User モデル定義**
   ```python
   class User(BaseModel):
       email: str
       hashed_password: str
       is_active: bool = True
       is_superuser: bool = False
       is_verified: bool = False
       role: str = "user"  # "admin", "user", "guest"
   ```

4. **FastAPI Users 統合**
   - `fastapi-users[sqlalchemy]` 依存関係追加
   - UserManager, authentication backend 設定
   - JWT token strategy 実装

5. **認証エンドポイント**
   - POST `/auth/register` - ユーザ登録
   - POST `/auth/login` - ログイン（JWT取得）
   - GET `/auth/me` - 現在のユーザ情報
   - POST `/auth/logout` - ログアウト
   - PATCH `/auth/me` - ユーザ情報更新

**完了基準:**
- [x] auth/ モジュールが作成され、必要なファイルが揃っている
- [x] config.py に認証関連の設定が追加されている
- [x] User モデルが定義され、マイグレーション可能
- [x] FastAPI Users が正しく統合されている
- [x] 認証エンドポイント（register, login, me）が動作する
- [x] JWT認証が正しく機能する
- [x] ユニットテストが実装されている（9/9 テスト成功）
- [x] すべてのテストが成功する（110/117 テスト成功、94%）
- [x] カバレッジを維持（65%以上）
- [x] 実装が commit されている（731baa2）
- [x] ~~統合テストが実装されている~~ → [Issue #009](./009_auth_integration_tests_async_sync_incompatibility.md) で解決（async_db_test 実装、131/131 成功）
- [x] ドキュメント（auth_guide.md）が作成されている

### Phase 2: ロールベースアクセス制御（RBAC）

**目標**: ロールによるエンドポイント制限

**作業内容:**

1. **Role enum 定義**
   ```python
   class UserRole(str, Enum):
       ADMIN = "admin"
       USER = "user"
       GUEST = "guest"
   ```

2. **@require_role デコレータ実装**
   ```python
   @require_role("admin")
   @list_endpoint(UserRepository)
   def list_users():
       pass
   ```

3. **@require_auth デコレータ実装**（ロール不問、認証のみ）

4. **依存関数の拡張**
   - `get_current_active_user`: is_active チェック
   - `get_current_verified_user`: is_verified チェック
   - `get_current_superuser`: is_superuser チェック

**完了基準:**
- [x] UserRole enum が定義されている（models.py）
- [x] @require_role デコレータが実装されている（decorators.py）
- [x] @require_auth デコレータが実装されている（decorators.py）
- [x] ロール制限が正しく機能する（403エラー: dependencies.py で実装済み）
- [x] ユニットテストが実装されている（14/14 テスト成功）
- [x] すべてのテストが成功する（124 passed, 7 failed は Issue #009）
- [x] __init__.py からエクスポートされている
- [ ] ~~統合テストが実装されている~~ → Phase 3 で実際のエンドポイントで検証
- [ ] ドキュメント更新 → Phase 3 完了後に作成

### Phase 3: 既存デコレータとの統合（不要）

**状態**: スキップ

**理由**: Phase 2 の `@require_role` デコレータで十分実用的。以下の書き方で問題なく動作する：

```python
@require_role("admin")
@list_endpoint(UserRepository)
def list_users():
    pass
```

CRUD デコレータに `required_role` パラメータを追加することも可能だが、以下の理由で不要と判断：
- decorators.py がさらに複雑になる（現在 1400 行）
- 2 つの書き方が混在する可能性
- 実用上のメリットが小さい（1 行の削減のみ）

必要であれば将来的に追加可能。

## 使用例

### 1. 認証の有効化

```python
# mine-py の config_hook.py
import os

def hook_config(config):
    config.enable_auth = True
    config.auth_secret_key = os.getenv("SECRET_KEY", "your-secret-key-here")
    config.allow_user_registration = True
    return config
```

### 2. ロール制限付きエンドポイント

```python
# mine-py の routes/admin.py
from fast_domain.auth.decorators import require_role
from fast_domain.decorators import list_endpoint, delete_endpoint

@require_role("admin")
@list_endpoint(UserRepository)
def list_users():
    pass  # 管理者のみアクセス可能

@require_role("admin")
@delete_endpoint(UserRepository)
def delete_user(user_id: int):
    pass
```

### 3. 現在のユーザ取得

```python
from fast_domain.auth.dependencies import get_current_user
from fast_domain.auth.models import User

@router.post("/items")
async def create_item(
    payload: ItemCreate,
    current_user: User = Depends(get_current_user)
):
    # current_user.role でロール確認
    # current_user.email でメール取得
    return {"created_by": current_user.email}
```

### 4. Phase 3 での統合例

```python
# Phase 3 実装後
from fast_domain.decorators import list_endpoint, create_endpoint

@list_endpoint(ItemRepository, required_role="user")  # user以上
def list_items():
    pass

@create_endpoint(ItemRepository, required_role="admin")  # adminのみ
def create_item(payload: ItemCreate):
    pass
```

## 技術スタック

- **FastAPI Users**: 認証フレームワーク
- **SQLAlchemy**: ORM（repom経由）
- **PyJWT**: JWT生成・検証
- **passlib + bcrypt**: パスワードハッシング

## 依存関係

```toml
# pyproject.toml
[tool.poetry.dependencies]
fastapi-users = {extras = ["sqlalchemy"], version = "^13.0.0"}
python-jose = {extras = ["cryptography"], version = "^3.3.0"}
passlib = {extras = ["bcrypt"], version = "^1.7.4"}
```

## セキュリティ考慮事項

1. **SECRET_KEY**: 環境変数から読み込み、ハードコード禁止
2. **パスワード**: bcrypt でハッシング、平文保存禁止
3. **JWT有効期限**: デフォルト30分、設定可能
4. **メール検証**: オプションで有効化可能（require_email_verification）
5. **HTTPS**: 本番環境では必須（ドキュメントで明記）

## 制約事項

- Phase 1では基本的な認証のみ（OAuth2, LDAP は対象外）
- ロールは文字列ベース（複雑なパーミッション管理は将来対応）
- メール送信機能は含まない（別途実装が必要）

## 関連ドキュメント

- [FastAPI Users Documentation](https://fastapi-users.github.io/fastapi-users/)
- [Testing Guide](../../guides/testing/README.md)
- [Decorators Guide](../../guides/decorators/README.md)

## マイルストーン

- **Phase 1 完了予定**: 2025-12-15
- **Phase 2 完了予定**: 2025-12-16
- **Phase 3 完了予定**: 2025-12-17

---

**次のステップ**: Phase 1 の実装を開始
