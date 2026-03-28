# Authentication Guide

`fast_domain.auth` は FastAPI Users を使った認証機能です。Bearer と Cookie の両方をサポートし、`/auth` 配下の認証 API、`current_user` 系 dependency、`require_auth()` / `require_role(...)` decorator を提供します。

## 関連実装
- config: `src/fast_domain/auth/config.py`
- backend: `src/fast_domain/auth/backend.py`
- dependencies: `src/fast_domain/auth/dependencies.py`
- decorators: `src/fast_domain/auth/decorators.py`
- routes: `src/fast_domain/auth/routes.py`
- models: `src/fast_domain/auth/models.py`

## 基本設定
auth は `config.auth.*` で設定します。

```python
def hook_config(config):
    config.auth.enable = True
    config.auth.secret_key = "your-secret-key"
    config.auth.enable_bearer = True
    config.auth.enable_cookie = True
    return config
```

主に使う設定:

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

`config.auth.backend`、`config.auth.enable_rbac`、`config.auth.require_email_verification` は現状の auth runtime では主要な切替として使っていません。設定項目として存在していても、現行運用判断は実装参照のうえで行ってください。

## 提供されるエンドポイント
デフォルトの `base_path` は `/auth` です。

- `POST /auth/login`
- `POST /auth/logout`
- `POST /auth/register`
- `GET /auth/me`
- `PATCH /auth/profile`
- `GET /auth/users/*`

パスは `config.auth.base_path` で変更できます。

## Bearer / Cookie
auth backend は app 構築時に現在の config から再構成されます。`config.auth.enable_bearer` と `config.auth.enable_cookie` の組み合わせに応じて backend が有効化されます。

```python
config.auth.enable_bearer = True
config.auth.enable_cookie = True
```

Cookie を使う場合は `cookie_secure`、`cookie_httponly`、`cookie_samesite` を環境に応じて調整します。

## 認証・認可の使い方
主な dependency / decorator:

- `require_auth()`
- `require_role(...)`
- `get_current_active_user`
- `get_optional_user`

`require_auth()` / `require_role(...)` は decorator として使えますが、内部実装は FastAPI dependency ベースです。

```python
@router.get("/tasks")
@require_auth()
@list_endpoint(TaskRepository)
def list_tasks():
    pass
```

`current_user` 引数がある endpoint では、認証済みユーザーが自動注入されます。

```python
@router.get("/users")
@require_role("admin")
@list_endpoint(UserRepository)
def list_users(current_user: User):
    return {"email": current_user.email}
```

`current_user` 引数が無い endpoint では、認証・認可チェックのみ行われます。

`get_optional_user` は認証任意の endpoint 用です。認証されていない場合は `None` を返します。

## default admin 作成
default admin の作成は Invoke task で行います。

```bash
poetry run invoke auth.create-admin
```

この task は `config.auth.default_admin_*` を参照します。詳細は [Default User Creation](./default_user_creation.md) を参照してください。

## テスト
auth のテストでは次を参照します。

- `docs/guides/testing/README.md`
- `tests/conftest.py`
- `src/fast_domain/testing.py`

主な fixture:

- `auth_client_factory`
- `auth_api_client`
- `auth_client_factory_async`
- `auth_api_client_async`

Cookie auth と decorator enforcement は integration test で確認します。`create_auth_test_client()` は test 用 config を適用したあとに auth backend を再構成するため、Bearer / Cookie 切替を test ごとに扱えます。

### admin 限定 API の標準パターン

consumer project が admin 限定 endpoint を test するときは、まず次の 3 パターンを固定します。

- 未認証: `401`
- 認証済み user: `403`
- 認証済み admin: `200` / `201`

標準例:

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

このパターンは `Info`、`assets`、`Tasks`、`/files/upload`、`/files/{path}` の admin 限定 endpoint でも共通です。

### Bearer / Cookie 切替の標準例

認証 backend の切替は `auth_client_factory(app, auth_config={...})` を使って test ごとに固定します。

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

Bearer を明示したい test では `authenticated_request(...)` を使い、Cookie を明示したい test では login 後の client cookie をそのまま使います。

## 注意
- auth 設定は `config.auth.*` を基準に読みます
- custom path を使う場合は `config.auth.base_path` を確認します
- `config.py` の直書きだけでなく `config_hook` 適用後の値で判断します
- `require_auth()` / `require_role(...)` は CRUD decorator を置き換えるものではなく、上に重ねる認可レイヤーです

## 関連ドキュメント
- [Client Guide](./client_guide.md)
- [Default User Creation](./default_user_creation.md)
- [Implementation Check](./implementation_check.md)
- [Testing Guide](../testing/README.md)
- [Config Hook Guide](../config_hook.md)
