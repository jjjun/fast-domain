# Authentication Guide

## 概要

fast-domain は FastAPI Users を統合した認証システムを提供します。JWT トークンベースの認証と、ロールベースアクセス制御（RBAC）をサポートします。

## 基本設定

### 1. 認証の有効化

```python
# config_hook.py
from fast_domain.config import config

# 認証機能を有効化
config.auth.enable = True
config.auth.secret_key = "your-secret-key-here"  # 本番環境では環境変数から読み込む

# オプション: カスタムUserモデルを使用する場合
# config.auth.user_model_location = "my_project.auth"  # デフォルト: "fast_domain.auth"

# オプション: create-admin コマンド用のデフォルト値
# config.auth.default_admin_email = "admin@localhost"
# config.auth.default_admin_password = "admin123"
# config.auth.default_admin_role = "admin"
```

**重要:** `config.auth.enable = True` にすると、`config.auth.user_model_location` で指定したパッケージから User モデルが自動的に読み込まれます。デフォルトでは `fast_domain.auth` が使用されます。

### 初期管理者ユーザーの作成

認証を有効化した後、最初の管理者ユーザーを作成します：

```bash
# Poetry Scripts を使用（推奨）
poetry run invoke auth.create-admin

# または、config の値を指定して作成
poetry run python -c "from fast_domain.auth.scripts.create_admin import create_admin_user_sync; create_admin_user_sync()"
```

デフォルトでは以下の管理者が作成されます：
- **メール**: `admin@localhost`
- **パスワード**: `admin123`
- **ロール**: `admin`

これらの値は `config.auth.default_admin_*` で変更できます。

### 2. ユーザー登録

```python
import requests

# ユーザー登録エンドポイント
response = requests.post(
    "http://localhost:8000/auth/register",
    json={
        "email": "user@example.com",
        "password": "securepassword123",
        "display_name": "John Doe",
        "avatar_url": "https://example.com/avatar.png",
        "role": "user"  # "admin", "user", "guest"
    }
)
```

`display_name` は必須です。`avatar_url` は任意で、URL 文字列のみを保持します。画像 upload 自体はこの API には含まれません。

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

## Cookie Authentication（ブラウザ向け認証）

fast-domain は Bearer トークン認証に加えて、Cookie ベースの認証をサポートします。これはブラウザベースのクライアント（SPA、Web アプリ）で特に有用です。

### Cookie 認証の設定

**デフォルトで有効:** fast-domain は Bearer と Cookie 認証の両方をデフォルトで有効にしています。設定不要でブラウザと API クライアントの両方に対応できます。

```python
# config_hook.py
from fast_domain.config import config

# デフォルト設定（変更不要）
config.auth.enable_bearer = True  # API クライアント向け（デフォルト: True）
config.auth.enable_cookie = True  # ブラウザ向け（デフォルト: True）

# オプション: Cookie を無効化したい場合（モバイルアプリ専用 API など）
# config.auth.enable_cookie = False

# オプション: Cookie 設定のカスタマイズ
config.auth.cookie_name = "access_token"      # デフォルト: "access_token"
config.auth.cookie_secure = True              # HTTPS のみ（本番環境推奨）
config.auth.cookie_httponly = True            # JavaScript からアクセス不可（XSS 対策）
config.auth.cookie_samesite = "lax"           # CSRF 対策（"lax" or "strict"）
```

**重要:** 認証バックエンドはアプリケーション起動時に生成されます。設定変更後は **必ずアプリケーションを再起動** してください。

### 統一ログインエンドポイント

fast-domain は Bearer トークンと Cookie 認証を **単一のログインエンドポイント** で処理します：

```python
# POST /auth/login
# - レスポンスボディに Bearer トークンを返す
# - enable_cookie=True の場合、Set-Cookie ヘッダーも設定
```

#### ブラウザからの利用例

```javascript
// JavaScript (fetch API)
const response = await fetch("http://localhost:8000/auth/login", {
    method: "POST",
    headers: {
        "Content-Type": "application/x-www-form-urlencoded"
    },
    body: new URLSearchParams({
        username: "user@example.com",
        password: "securepassword123"
    }),
    credentials: "include"  // Cookie を有効化
});

const data = await response.json();
// data.access_token: Bearer トークン（API クライアント用）
// Set-Cookie ヘッダー: Cookie（ブラウザが自動保存）

// 以降のリクエストでは Cookie が自動送信される
const meResponse = await fetch("http://localhost:8000/auth/me", {
    credentials: "include"  // Cookie を送信
});
```

`GET /auth/me` は `email`, `role` に加えて `display_name` と `avatar_url` を返します。

### プロフィール更新

プロフィール表示用の情報は専用 endpoint で更新します。

```python
response = requests.patch(
    "http://localhost:8000/auth/profile",
    headers={"Authorization": f"Bearer {token}"},
    json={
        "display_name": "Updated Name",
        "avatar_url": "https://example.com/new-avatar.png",
    },
)
```

`PATCH /auth/profile` は認証済みユーザー自身の `display_name` と `avatar_url` を更新します。`avatar_url` は `null` を送るとクリアできます。

### Bearer と Cookie の併用

**デフォルトで両方有効:** fast-domain はデフォルトで Bearer と Cookie の両方を有効にしています。クライアントが柔軟に認証方式を選択できます：

```python
# config_hook.py（デフォルト設定）
config.auth.enable_bearer = True   # デフォルト: True
config.auth.enable_cookie = True   # デフォルト: True（変更しました）
```

**優先順位:** Bearer トークンが Cookie より優先されます（FastAPI Users の仕様）。

#### 認証方式の選択

**デフォルトで両方使える:** fast-domain は両方の認証方式をデフォルトで有効にしているため、クライアントが自由に選択できます。

| クライアントタイプ | 自動的に使われる認証方式 | 備考 |
|------------------|---------------------|------|
| モバイルアプリ | Bearer トークン | Cookie サポートなし |
| SPA (React, Vue) | Cookie（自動送信） | Bearer も使用可能 |
| サーバーサイド API | Bearer トークン | Authorization ヘッダー |
| デスクトップアプリ | Bearer トークン | Cookie ストアなし |

**無効化が必要なケース:**
- モバイルアプリ専用 API：`config.auth.enable_cookie = False`
- CSRF リスクを避けたい：`config.auth.enable_cookie = False`
- マイクロサービス間通信：Bearer のみで十分

### Cookie 認証のセキュリティ設定

Cookie 認証を使用する場合、以下のセキュリティ設定を必ず行ってください：

```python
# config_hook.py - 本番環境の推奨設定
config.auth.cookie_secure = True      # HTTPS のみで送信（必須）
config.auth.cookie_httponly = True    # JavaScript からアクセス不可（XSS 対策）
config.auth.cookie_samesite = "lax"   # CSRF 対策（"strict" も可）
config.auth.cookie_max_age = 1800     # 30分で自動失効（デフォルト: 3600）
```

**開発環境での注意:**
- `cookie_secure = True` は HTTPS が必要です
- HTTP でテストする場合は `cookie_secure = False` に設定
- 本番環境では **必ず** `cookie_secure = True` にしてください

### ログアウト

```python
# POST /auth/logout
# - enable_cookie=True の場合、Cookie をクリア
# - enable_bearer=True でも動作（トークン無効化はクライアント側で実施）
```

```javascript
// JavaScript
await fetch("http://localhost:8000/auth/logout", {
    method: "POST",
    credentials: "include"  // Cookie を送信
});
// Cookie が削除され、次回アクセス時は 401 Unauthorized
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

## デフォルトユーザーの自動作成（開発環境向け）

開発環境では、アプリケーション起動時に管理者ユーザーを自動作成できます。

```python
# config_hook.py
config.enable_auth = True
config.auth_create_default_user = True  # デフォルトユーザー作成を有効化
config.auth_default_user_email = "admin@localhost"
config.auth_default_user_password = "admin123"
config.auth_default_user_role = "admin"
```

**⚠️ 本番環境では必ず無効化してください！**

詳細は **[デフォルトユーザー作成ガイド](./default_user_creation.md)** を参照してください。

## カスタムUserモデルの使用

fast-domain のデフォルト User モデルを使わず、親プロジェクト独自の User モデルを使用できます。

### カスタムUserモデルの作成

```python
# my_project/auth/models.py
from fast_domain.auth.models import User as BaseUser

class CustomUser(BaseUser):
    """プロジェクト固有のUserモデル"""
    __tablename__ = "custom_users"
    
    # 追加フィールド
    department: str = Column(String(100), nullable=True)
    employee_id: str = Column(String(50), unique=True, nullable=True)
    
    def __repr__(self):
        return f"<CustomUser {self.email} ({self.department})>"
```

### config での設定

```python
# my_project/config_hook.py
def hook_config(config):
    # 認証を有効化
    config.enable_auth = True
    config.auth_secret_key = os.getenv("SECRET_KEY")
    
    # カスタムUserモデルの場所を指定
    config.auth_user_model_location = "my_project.auth"
    
    return config
```

### 注意事項

- カスタムUserモデルは `fast_domain.auth.models.User` を継承する必要があります
- FastAPI Users の `SQLAlchemyBaseUserTable` を正しく実装してください
- `__tablename__` を変更してテーブル名の競合を避けてください
- マイグレーションツール（Alembic等）でテーブルを作成してください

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

## Optional Authentication（認証任意）

多くの API では、未ログイン状態でもアクセス可能だが、ログイン中はパーソナライズされた情報を返したいケースがあります。`get_optional_user` を使用すると、認証を任意にできます。

### 基本的な使い方

```python
from fast_domain.auth import get_optional_user, User
from typing import Optional
from fastapi import Depends, APIRouter

router = APIRouter()

@router.get("/items")
def list_items(current_user: Optional[User] = Depends(get_optional_user)):
    """認証は任意で、ログイン状態に応じて結果を変える"""
    if current_user:
        # ログイン済み：パーソナライズされた結果
        return {
            "items": get_items_for_user(current_user.id),
            "favorites": get_user_favorites(current_user.id)
        }
    else:
        # 未ログイン：デフォルトの結果
        return {"items": get_public_items()}
```

### 実用例

#### 例1: 商品一覧API

```python
@router.get("/products")
def list_products(current_user: Optional[User] = Depends(get_optional_user)):
    """商品一覧を返す。ログイン中はお気に入り状態も含む"""
    products = get_all_products()
    
    if current_user:
        # ログイン中：お気に入り情報を追加
        favorites = get_user_favorites(current_user.id)
        for product in products:
            product["is_favorite"] = product["id"] in favorites
    
    return {"products": products}
```

#### 例2: 記事一覧API

```python
@router.get("/articles")
def list_articles(current_user: Optional[User] = Depends(get_optional_user)):
    """記事一覧を返す。ログイン中は「いいね」状態も含む"""
    articles = get_public_articles()
    
    if current_user:
        # ログイン中：「いいね」情報を追加
        liked_articles = get_user_likes(current_user.id)
        for article in articles:
            article["is_liked"] = article["id"] in liked_articles
    
    return {"articles": articles}
```

### get_current_active_user との違い

| 依存関数 | 認証なし時 | 認証エラー時 | is_active=False | 戻り値 | ユースケース |
|---------|-----------|-------------|-----------------|--------|------------|
| `get_current_active_user` | 401 エラー | 401 エラー | 401 エラー | `User` | 認証必須のエンドポイント |
| `get_optional_user` | `None` 返却 | `None` 返却 | `None` 返却 | `Optional[User]` | 認証任意のエンドポイント |

**重要な違い:**
- `get_current_active_user`: トークンがない、または無効な場合に **HTTPException を投げる（401）**
- `get_optional_user`: トークンがない、または無効な場合に **None を返す（エラーなし）**

### デコレータとの組み合わせ（制限事項）

現在、`@list_endpoint` などの fast-domain デコレータは `get_optional_user` を直接サポートしていません。Optional 認証が必要な場合は、手動でエンドポイントを実装してください：

```python
from fast_domain.auth import get_optional_user
from typing import Optional

# ❌ デコレータとの組み合わせは未対応
# @list_endpoint では current_user パラメータを直接使用できません

# ✅ 代わりに手動実装を推奨
@router.get("/items")
def list_items(
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user)
):
    repo = ItemRepository(db)
    if current_user:
        return repo.find_all_for_user(current_user.id)
    return repo.find_all_public()
```

### 技術的詳細

`get_optional_user` は FastAPI Users の `current_user(optional=True)` 機能を使用しています：

```python
# fast_domain/auth/dependencies.py
current_user_optional = fastapi_users.current_user(optional=True)

async def get_optional_user(
    user: Optional[User] = Depends(current_user_optional)
) -> Optional[User]:
    return user
```

この実装により：
- トークンがない場合：`None` を返す（エラーなし）
- トークンが無効な場合：`None` を返す（エラーなし）
- トークンが有効な場合：`User` オブジェクトを返す
- 非アクティブユーザー：`None` を返す（optional=True のため）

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

# この場合:
# - @require_role と @require_auth は何もチェックしない
# - User モデルは読み込まれない（メモリ節約）
# - 認証エンドポイント (/auth/*) も利用できない
```

## エンドポイント一覧

認証機能は以下のエンドポイントを提供します：

```
POST   /auth/register      # ユーザー登録
POST   /auth/login         # ログイン（JWT トークン取得）
POST   /auth/logout        # ログアウト
GET    /auth/me            # 現在のユーザー情報
PATCH  /auth/profile       # display_name / avatar_url の更新
PATCH  /auth/me            # 現在のユーザー情報の更新
GET    /auth/{id}          # 特定ユーザーの情報（管理者のみ）
PATCH  /auth/{id}          # 特定ユーザーの情報更新（管理者のみ）
DELETE /auth/{id}          # 特定ユーザーの削除（管理者のみ）
```

**Note:** FastAPI Users の仕様により、ログインエンドポイントは `/auth/login` です（`/auth/jwt/login` ではありません）。

### エンドポイントパスのカスタマイズ

エンドポイントのベースパスは `config.auth.base_path` で変更できます：

```python
# config_hook.py
from fast_domain.config import config

# デフォルト: "/auth"
config.auth.base_path = "/auth"

# カスタマイズ例: "/api/v1/auth"
config.auth.base_path = "/api/v1/auth"
```

`base_path` を変更すると、すべての認証エンドポイントが自動的に変更されます：

```python
# config.auth.base_path = "/api/v1/auth" の場合
config.auth.register_endpoint   # → "/api/v1/auth/register"
config.auth.login_endpoint      # → "/api/v1/auth/login"
config.auth.logout_endpoint     # → "/api/v1/auth/logout"
config.auth.me_endpoint         # → "/api/v1/auth/me"
config.auth.token_url           # → "api/v1/auth/login" (BearerTransport用)
```

**推奨:** 特別な理由がない限り、デフォルトの `/auth` を使用することを推奨します（FastAPI Users のベストプラクティス）。

**テスト範囲の注意:** 統合テストはデフォルトの `/auth` パスのみをカバーしています。カスタムパス（例: `/api/v1/auth`）に変更した場合、実際の動作は統合テストで保証されません。変更後は手動テストを実施してください。

## トラブルシューティング

### 401 Unauthorized エラー

- トークンが期限切れ → 再ログイン
- トークンの形式が不正 → `Bearer {token}` の形式を確認
- `enable_auth = False` の場合 → 認証が無効化されている

### 403 Forbidden エラー

- ロールが不足 → 必要なロール（admin, user, guest）を確認
- ロール階層を理解 → admin は user と guest のエンドポイントにもアクセス可能

### 認証テストの作成

fast-domain は認証機能のテストを簡単にする fixtures とヘルパー関数を提供しています。

詳細は **[Testing Guide - 認証テスト用 Fixtures](../testing/README.md#認証テスト用-fixtures)** を参照してください。

**簡単な例:**
```python
def test_user_login(auth_api_client):
    """ユーザーログインのテスト"""
    from fast_domain.testing import create_test_user_with_role, authenticated_request
    
    # ユーザー作成とログイン
    auth_data = create_test_user_with_role(
        auth_api_client,
        email="test@example.com",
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
```

---

**関連ドキュメント:**

- [Testing Guide](../testing/README.md) - 認証を含むテストの書き方
- [Client Guide](./client_guide.md) - クライアント側の実装ガイド
- [Default User Creation](./default_user_creation.md) - 初期管理者ユーザー作成
