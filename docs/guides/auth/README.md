# Authentication Guide

`fast_domain.auth` は FastAPI Users をベースにした認証機能です。Bearer / Cookie backend、`/auth` 配下の認証 API、`current_user` dependency、`require_auth()` / `require_role(...)` decorator を提供します。

## 関連実装

- config: `src/fast_domain/auth/config.py`
- backend: `src/fast_domain/auth/backend.py`
- dependencies: `src/fast_domain/auth/dependencies.py`
- decorators: `src/fast_domain/auth/decorators.py`
- API: `src/fast_domain/auth/api/routes.py`
- models: `src/fast_domain/auth/models.py`

## 基本設定

auth の設定は `config.auth.*` で行います。

```python
def hook_config(config):
    config.auth.enable = True
    config.auth.secret_key = "your-secret-key"
    config.auth.enable_bearer = True
    config.auth.enable_cookie = True
    return config
```

主な設定:

- `config.auth.enable`
- `config.auth.secret_key`
- `config.auth.algorithm`
- `config.auth.access_token_expire_minutes`
- `config.auth.enable_bearer`
- `config.auth.enable_cookie`
- `config.auth.cookie_name`
- `config.auth.cookie_secure`
- `config.auth.cookie_httponly`
- `config.auth.cookie_samesite`
- `config.auth.allow_user_registration`
- `config.auth.base_path`
- `config.auth.default_admin_email`
- `config.auth.default_admin_password`
- `config.auth.default_admin_role`

## 認証エンドポイント

デフォルトの `base_path` は `/auth` です。

- `POST /auth/login`
- `POST /auth/logout`
- `POST /auth/register`
- `GET /auth/me`
- `PATCH /auth/profile`
- `GET /auth/users/*`

`config.auth.base_path` で変更できます。

## Bearer / Cookie

auth backend は app 構築時の config から再構成されます。`config.auth.enable_bearer` と `config.auth.enable_cookie` の組み合わせで有効な backend が決まります。

```python
config.auth.enable_bearer = True
config.auth.enable_cookie = True
```

Cookie を使う場合は `cookie_secure`、`cookie_httponly`、`cookie_samesite` も合わせて設定します。

## 認証・認可の使い方

主な dependency / decorator:

- `require_auth()`
- `require_role(...)`
- `get_current_active_user`
- `get_optional_user`

`require_auth()` / `require_role(...)` は decorator として書けますが、内部実装は FastAPI dependency ベースです。

```python
@router.get("/tasks")
@require_auth()
@list_endpoint(TaskRepository)
def list_tasks():
    pass
```

`current_user` 引数がある endpoint では、自動注入されたユーザーをそのまま使えます。

```python
@router.get("/users")
@require_role("admin")
@list_endpoint(UserRepository)
def list_users(current_user: User):
    return {"email": current_user.email}
```

`current_user` 引数が無い endpoint では、認証・認可チェックだけが行われます。`get_optional_user` は optional auth endpoint 用です。

## default admin の作成

default admin は Invoke task で作成します。

```bash
poetry run invoke auth.create-admin
```

詳細は [Default User Creation](./default_user_creation.md) を参照してください。

## 認証付き API のテスト

認証付き API のテストでは、次を入口にします。

- `docs/guides/testing/README.md`
- `tests/conftest.py`
- `src/fast_domain/testing.py`

主な fixture:

- `auth_client_factory`
- `auth_api_client`

Cookie auth と decorator enforcement は integration test で確認します。`create_auth_test_client()` は test 用 config を適用したあとに auth backend を再構成するため、Bearer / Cookie 切替を test ごとに扱えます。

### Admin 限定 API の標準パターン

consumer project が admin 限定 endpoint を test するときは、次の 3 パターンを標準にします。

- 未認証: `401`
- 認証済み一般 user: `403`
- 認証済み admin: `200` / `201`

```python
def test_admin_only_endpoint_requires_auth(auth_api_client):
    response = auth_api_client.get("/admin/endpoint")
    assert response.status_code == 401
```

```python
def test_admin_only_endpoint_forbids_regular_user(auth_api_client):
    auth = create_test_user_with_role(
        auth_api_client,
        email="user@example.com",
        role="user",
    )

    response = authenticated_request(
        auth_api_client,
        "GET",
        "/admin/endpoint",
        auth["access_token"],
    )
    assert response.status_code == 403
```

```python
def test_admin_only_endpoint_allows_admin(auth_api_client):
    auth = create_test_user_with_role(
        auth_api_client,
        email="admin@example.com",
        role="admin",
    )

    response = authenticated_request(
        auth_api_client,
        "GET",
        "/admin/endpoint",
        auth["access_token"],
    )
    assert response.status_code == 200
```

このパターンは `Info`、`assets`、`Tasks`、`/files/upload`、`/files/{path}` でも実例があります。

### Bearer / Cookie 切替

```python
client = auth_client_factory(
    app,
    auth_config={"enable_bearer": True, "enable_cookie": False},
)
```

```python
client = auth_client_factory(
    app,
    auth_config={"enable_bearer": False, "enable_cookie": True},
)
```

```python
client = auth_client_factory(
    app,
    auth_config={"enable_bearer": True, "enable_cookie": True},
)
```

Bearer を使う test では `authenticated_request(...)` を使い、Cookie を使う test では login 後の client cookie をそのまま使います。

### Transaction Dependency を使う project

consumer project の write endpoint が `repom.database.get_db_transaction` のような transaction dependency を使う場合は、`sync_db_session` と `transaction_dependency` を opt-in で渡します。

```python
from repom.database import get_db_transaction

client = auth_client_factory(
    app,
    sync_db_session=db_test,
    transaction_dependency=get_db_transaction,
)
```

`create_auth_test_client(...)` でも同じ指定ができます。  
auth helper が共通で面倒を見るのは auth 関連 dependency と DB session までで、project 固有の write transaction dependency は明示指定する前提です。

## 関連ドキュメント

- [Client Guide](./client_guide.md)
- [Default User Creation](./default_user_creation.md)
- [Implementation Check](./implementation_check.md)
- [Testing Guide](../testing/README.md)
- [Consumer Project Admin Auth Test Migration](../tmp/consumer_admin_auth_test_migration_2026-03-28.md)
- [Config Hook Guide](../config_hook.md)
