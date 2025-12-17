# デフォルトユーザー自動作成ガイド

fast-domain では、開発環境で便利なデフォルトユーザーの自動作成機能を提供します。

## 概要

アプリケーション起動時に、管理者用のデフォルトユーザーを自動作成できます。これにより：

- 開発環境でのログインテストが容易になる
- 手動でユーザーを作成する手間が省ける
- チーム開発で共通のテストユーザーを使用できる

**⚠️ 本番環境では無効化してください！**

## 基本設定

`config_hook.py` で以下の設定を行います：

```python
from fast_domain.config import config

# 認証機能を有効化
config.enable_auth = True

# デフォルトユーザー作成を有効化
config.auth_create_default_user = True

# デフォルトユーザーの設定（オプション）
config.auth_default_user_email = "admin@localhost"
config.auth_default_user_password = "admin123"
config.auth_default_user_role = "admin"
```

## Lifecycle Hook の自動登録

`auth_create_default_user = True` に設定すると、以下の Lifecycle Hook が自動的に登録されます：

```
fast_domain.auth.lifespan:create_default_user_lifespan
```

この Hook は：
1. アプリケーション起動時に実行される
2. 指定されたメールアドレスでユーザーが存在しない場合のみ作成
3. パスワードは bcrypt でハッシュ化される
4. エラーが発生してもアプリは起動する（警告のみ）

## 設定パラメータ

### auth_create_default_user

- **型**: `bool`
- **デフォルト**: `False`
- **説明**: 起動時にデフォルトユーザーを作成するかどうか

```python
config.auth_create_default_user = True
```

### auth_default_user_email

- **型**: `str`
- **デフォルト**: `"admin@localhost"`
- **説明**: デフォルトユーザーのメールアドレス

```python
config.auth_default_user_email = "dev@example.com"
```

### auth_default_user_password

- **型**: `str`
- **デフォルト**: `"admin123"`
- **説明**: デフォルトユーザーのパスワード（平文で指定、自動的にハッシュ化される）

```python
config.auth_default_user_password = "mysecurepassword"
```

### auth_default_user_role

- **型**: `str`
- **デフォルト**: `"admin"`
- **説明**: デフォルトユーザーのロール（`"admin"`, `"user"`, `"guest"`）

```python
config.auth_default_user_role = "admin"
```

## 動作確認

アプリケーションを起動すると、以下のメッセージが表示されます：

```bash
# 初回起動時（ユーザー作成）
✅ Default user created: admin@localhost (role: admin)

# 2回目以降（既存ユーザー）
ℹ️  Default user already exists: admin@localhost
```

## ログイン方法

作成されたデフォルトユーザーでログインできます：

```bash
# cURLでログイン
curl -X POST http://localhost:8110/auth/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=admin@localhost&password=admin123"

# レスポンス
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer"
}
```

## テストでの利用

テストコードでも同じユーザーを使用できます：

```python
import pytest

@pytest.mark.asyncio
async def test_login_with_default_user(auth_enabled_client):
    """デフォルトユーザーでログインできることを確認"""
    from fast_domain.config import config
    
    response = auth_enabled_client.post(
        "/auth/login",
        data={
            "username": config.auth_default_user_email,
            "password": config.auth_default_user_password,
        }
    )
    assert response.status_code == 200
    assert "access_token" in response.json()
```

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
