# Authentication Guide

## 概要

fast-domain は FastAPI Users を統合した認証システムを提供します。JWT トークンベースの認証と、ロールベースアクセス制御（RBAC）をサポートします。

## 基本設定

### 1. 認証の有効化

```python
# config.py または環境変数
from fast_domain.config import config

config.enable_auth = True
config.secret_key = "your-secret-key-here"  # 本番環境では環境変数から読み込む
config.db_uri = "sqlite:///./data/fast_domain/fast_domain.db"
```

### 2. ユーザー登録

```python
import requests

# ユーザー登録エンドポイント
response = requests.post(
    "http://localhost:8000/auth/register",
    json={
        "email": "user@example.com",
        "password": "securepassword123",
        "role": "user"  # "admin", "user", "guest"
    }
)
```

### 3. ログイン

```python
# ログインしてトークン取得
response = requests.post(
    "http://localhost:8000/auth/login",
    data={
        "username": "user@example.com",  # OAuth2 仕様により "username" を使用
        "password": "securepassword123"
    }
)

token = response.json()["access_token"]

# 以降のリクエストで使用
headers = {"Authorization": f"Bearer {token}"}
```

## ロールベースアクセス制御（RBAC）

### ロール階層

fast-domain は以下のロール階層を提供します：

```
admin > user > guest
```

- **admin**: すべての権限（admin, user, guest のエンドポイントにアクセス可能）
- **user**: 一般ユーザー権限（user, guest のエンドポイントにアクセス可能）
- **guest**: 最小限の権限（guest のエンドポイントのみアクセス可能）

### @require_role デコレータ

特定のロールを持つユーザーのみアクセスを許可します。

```python
from fast_domain.auth import require_role
from fast_domain import list_endpoint
from repositories import UserRepository

@require_role("admin")
@list_endpoint(UserRepository)
def list_users():
    """管理者のみがユーザー一覧を取得できる"""
    pass

@require_role("user")
@list_endpoint(ProductRepository)
def list_products():
    """一般ユーザー以上が商品一覧を取得できる（admin も可）"""
    pass
```

### @require_auth デコレータ

認証されたユーザーのみアクセスを許可（ロールは問わない）。

```python
from fast_domain.auth import require_auth

@require_auth()
@list_endpoint(TaskRepository)
def list_tasks():
    """ログインユーザーなら誰でもタスク一覧を取得できる"""
    pass
```

## 現在のユーザー情報へのアクセス

エンドポイント内で現在のユーザー情報を取得できます。

```python
from fast_domain.auth.models import User
from fastapi import Depends
from fast_domain.auth.dependencies import get_current_active_user

@require_role("user")
@list_endpoint(TaskRepository)
def list_my_tasks(current_user: User = Depends(get_current_active_user)):
    """現在のユーザーのタスクのみ取得"""
    # current_user.id, current_user.email, current_user.role が利用可能
    return {"user_id": current_user.id, "email": current_user.email}
```

## セキュリティのベストプラクティス

### 1. Secret Key の管理

```python
# ❌ ハードコーディングは避ける
config.secret_key = "my-secret-key"

# ✅ 環境変数から読み込む
import os
config.secret_key = os.getenv("FAST_DOMAIN_SECRET_KEY")
```

### 2. パスワードポリシー

FastAPI Users はデフォルトで bcrypt によるパスワードハッシュ化を行います。推奨：

- 最小8文字以上
- 英数字と記号の組み合わせ
- ユーザー登録時にバリデーション実装

### 3. 認証無効化（開発環境）

```python
# テスト・開発環境では認証を無効化できる
config.enable_auth = False

# この場合、@require_role と @require_auth は何もチェックしない
```

## エンドポイント一覧

認証機能は以下のエンドポイントを提供します：

```
POST   /auth/register      # ユーザー登録
POST   /auth/login         # ログイン（JWT トークン取得）
POST   /auth/logout        # ログアウト
GET    /auth/users/me      # 現在のユーザー情報
```

## トラブルシューティング

### 401 Unauthorized エラー

- トークンが期限切れ → 再ログイン
- トークンの形式が不正 → `Bearer {token}` の形式を確認
- `enable_auth = False` の場合 → 認証が無効化されている

### 403 Forbidden エラー

- ロールが不足 → 必要なロール（admin, user, guest）を確認
- ロール階層を理解 → admin は user と guest のエンドポイントにもアクセス可能

### テスト時の認証スキップ

```python
# conftest.py
@pytest.fixture(autouse=True)
def disable_auth():
    original = config.enable_auth
    config.enable_auth = False
    yield
    config.enable_auth = original
```

---

**関連ドキュメント:**

- [Testing Guide](./testing_guide.md) - 認証を含むテストの書き方
- [FastAPI Integration](./fastapi_integration.md) - FastAPI との統合詳細
