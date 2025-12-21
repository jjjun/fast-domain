# 初期管理者ユーザー作成ガイド

fast-domain では、認証機能を有効化した後に初期管理者ユーザーを作成するための CLI コマンドを提供します。

## 概要

`create-admin` コマンドを使用して、管理者ユーザーを簡単に作成できます。これにより：

- 開発環境でのログインテストが容易になる
- 手動でユーザーを作成する手間が省ける
- チーム開発で共通のテストユーザーを使用できる
- 本番環境でも安全に初期管理者を作成できる

## 基本的な使い方

### 1. 認証機能を有効化

`config_hook.py` で認証を有効化します：

```python
from fast_domain.config import config

# 認証機能を有効化
config.auth.enable = True
config.auth.secret_key = "your-secret-key-here"
```

### 2. create-admin コマンドを実行

```bash
# デフォルト値で作成
poetry run create-admin

# カスタム値で作成（対話的に入力）
poetry run create-admin
# Email: custom@example.com
# Password: custom-password
# Role (admin/user) [admin]: admin
```

### 3. 作成されたユーザーでログイン

```bash
curl -X POST http://localhost:8110/auth/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=admin@localhost&password=admin123"
```

**Note:** ログインエンドポイントのパスは `config.auth.base_path` で変更できます（デフォルト: `/auth`）。カスタマイズしている場合は適宜置き換えてください。

## 設定パラメータ

`config_hook.py` で以下の設定を変更できます：

### default_admin_email

- **型**: `str`
- **デフォルト**: `"admin@localhost"`
- **説明**: `create-admin` コマンドで使用されるデフォルトのメールアドレス

```python
config.auth.default_admin_email = "dev@example.com"
```

### default_admin_password

- **型**: `str`
- **デフォルト**: `"admin123"`
- **説明**: `create-admin` コマンドで使用されるデフォルトのパスワード（平文で指定、自動的にハッシュ化される）

```python
config.auth.default_admin_password = "mysecurepassword"
```

### default_admin_role

- **型**: `str`
- **デフォルト**: `"admin"`
- **説明**: `create-admin` コマンドで使用されるデフォルトのロール（`"admin"`, `"user"`, `"guest"`）

```python
config.auth.default_admin_role = "admin"
```

## コマンドオプション

`create-admin` コマンドは、以下の方法で実行できます：

### 方法1: 対話的に入力（推奨）

```bash
poetry run create-admin
```

メール、パスワード、ロールを対話的に入力できます。

### 方法2: config の値を使用

`config_hook.py` で設定した値が自動的に使用されます：

```python
# config_hook.py
config.auth.default_admin_email = "admin@localhost"
config.auth.default_admin_password = "admin123"
config.auth.default_admin_role = "admin"
```

### 方法3: プログラムから呼び出し

```python
from fast_domain.scripts.create_user import create_admin_user
from repom.db import get_session

session = get_session()
try:
    create_admin_user(
        email="custom@example.com",
        password="custom-password",
        role="admin",
        is_superuser=True,
        session=session,
    )
    session.commit()
finally:
    session.close()
```

## エラーハンドリング

`create-admin` コマンドは以下のエラーを検出します：

### 重複メールアドレス

```bash
poetry run create-admin
# Error: User with email 'admin@localhost' already exists.
```

既存のユーザーと重複する場合はエラーになります。

### 認証機能が無効

```bash
poetry run create-admin
# Error: Authentication is disabled. Enable auth in config first.
```

`config.auth.enable = True` を設定してください。

### シークレットキーが未設定

```bash
poetry run create-admin
# Error: auth.secret_key is not set in config.
```

`config.auth.secret_key` を設定してください。

## テストでの利用

テストコードでは、`create_admin_user()` 関数を直接呼び出すことができます：

```python
import pytest
from fast_domain.scripts.create_user import create_admin_user

def test_create_admin_in_test(db_test, test_config):
    """テスト内で管理者ユーザーを作成"""
    test_config.auth.enable = True
    test_config.auth.secret_key = "test-secret-key"
    
    # テスト用のセッションを渡す（Transaction Rollback で自動クリーンアップ）
    create_admin_user(
        email="test-admin@example.com",
        password="testpass123",
        role="admin",
        is_superuser=True,
        session=db_test,  # ← 重要: テスト用セッションを渡す
    )
    
    # 検証
    from fast_domain.auth.models import User
    user = db_test.query(User).filter(User.email == "test-admin@example.com").first()
    assert user is not None
    assert user.role == "admin"
```

**重要**: テストで `create_admin_user()` を呼ぶ場合は、必ず `session=db_test` を渡してください。これにより、Transaction Rollback が正しく動作します。

## pytest fixtures との併用

テストコードでは、`test_user` / `admin_user` fixtures を使用することを推奨します：

```python
import pytest

@pytest.mark.asyncio
async def test_with_fixture(test_user):
    """Fixture を使ったテスト（推奨）"""
    assert test_user.email == "test@test.com"
    # パスワード: "testpass123"

@pytest.mark.asyncio
async def test_with_admin(admin_user):
    """管理者 Fixture を使ったテスト"""
    assert admin_user.role == "admin"
    # パスワード: "adminpass123"
```

**詳細は `/docs/guides/testing_guide.md` を参照してください。**

## セキュリティ注意事項

### 本番環境では無効化する

```python
# 本番環境の config_hook.py
import os

if os.getenv("ENV") == "production":
    config.auth_create_default_user = False  # 必ず無効化
```

### 環境変数でパスワードを管理

```python
import os

config.auth_create_default_user = True
config.auth_default_user_password = os.getenv(
    "DEFAULT_USER_PASSWORD",
    "admin123"  # フォールバック（開発環境のみ）
)
```

### デフォルトユーザーの削除

本番デプロイ前に、デフォルトユーザーを削除してください：

```python
# マイグレーションスクリプト例
from repom.db import get_session
from fast_domain.auth.models import User

session = get_session()
default_user = session.query(User).filter_by(email="admin@localhost").first()
if default_user:
    session.delete(default_user)
    session.commit()
    print("Deleted default user")
```

## トラブルシューティング

### ユーザーが作成されない

1. `config.enable_auth = True` が設定されているか確認
2. `config.auth_create_default_user = True` が設定されているか確認
3. データベースが正しく初期化されているか確認

```python
# デバッグ用コード
print(f"enable_auth: {config.enable_auth}")
print(f"auth_create_default_user: {config.auth_create_default_user}")
print(f"lifecycle_hooks: {config.lifecycle_hooks}")
```

### パスワードが合わない

- パスワードは bcrypt でハッシュ化されます
- 設定したパスワードと、ログイン時のパスワードが一致しているか確認

### エラーが発生する

アプリケーション起動時のログを確認してください：

```bash
⚠️  Failed to create default user: <エラーメッセージ>
```

## 関連ドキュメント

- **[認証ガイド](/docs/guides/auth/README.md)** - 認証機能全般
- **[テストガイド](/docs/guides/testing_guide.md)** - テスト用 fixtures
- **[Lifecycle Hooks](/docs/guides/lifecycle_hooks.md)** - Lifecycle Hook の詳細

---

**最終更新:** 2025-12-17
