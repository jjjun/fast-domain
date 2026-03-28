# Authentication Guide

`fast_domain.auth` は、FastAPI Users を基盤にした認証機能です。  
現在は Bearer と Cookie の両方をサポートし、`/auth` 配下の API と role ベースの decorator を提供します。

## 関連実装

- config: `src/fast_domain/auth/config.py`
- routes: `src/fast_domain/auth/routes.py`
- backend: `src/fast_domain/auth/backend.py`
- dependencies: `src/fast_domain/auth/dependencies.py`
- decorators: `src/fast_domain/auth/decorators.py`
- models: `src/fast_domain/auth/models.py`

## 有効化

```python
def hook_config(config):
    config.auth.enable = True
    config.auth.secret_key = "your-secret-key"
    return config
```

主な設定は `config.auth.*` 配下にあります。  
旧来の `config.enable_auth` や `config.auth_secret_key` では判断しないでください。

## 主な設定項目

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

## 現在のエンドポイント

デフォルトの `base_path` は `/auth` です。

- `POST /auth/login`
- `POST /auth/logout`
- `POST /auth/register`
- `GET /auth/me`
- `PATCH /auth/profile`
- `GET /auth/users/*`

実際の path は `config.auth.base_path` によって変わります。

## Bearer / Cookie

現在の `AuthConfig` では、Bearer と Cookie の両方が有効です。

```python
config.auth.enable_bearer = True
config.auth.enable_cookie = True
```

ブラウザ向けに Cookie を使う場合は、`cookie_secure` などの設定を明示的に確認してください。

## role ベースアクセス

主な decorator / dependency:

- `require_role(...)`
- `require_auth()`
- `get_current_active_user`
- `get_optional_user`

`get_optional_user` は認証任意の endpoint 用です。  
トークンがない、または無効な場合でも `None` を返します。

## 初期管理者ユーザー

初期管理者作成の正規導線は Invoke タスクです。

```bash
poetry run invoke auth.create-admin
```

このタスクは `config.auth.default_admin_*` を参照します。  
詳細は [Default User Creation](./default_user_creation.md) を参照してください。

## テスト

認証テストでは次を確認してください。

- `docs/guides/testing/README.md`
- `tests/conftest.py`
- `src/fast_domain/testing.py`

代表的な fixture:

- `auth_client_factory`
- `auth_api_client`
- `auth_client_factory_async`
- `auth_api_client_async`

## 実装上の注意

- 認証バックエンドは config に依存するため、`config.auth.*` を基準に読む
- custom path を使う場合は `config.auth.base_path` を見る
- `config.py` 単体ではなく、`CONFIG_HOOK` 適用後の最終設定で判断する
- 初期管理者作成の説明は、旧 Poetry script 前提ではなく Invoke 前提で考える

## 関連ドキュメント

- [Client Guide](./client_guide.md)
- [Default User Creation](./default_user_creation.md)
- [Implementation Check](./implementation_check.md)
- [Testing Guide](../testing/README.md)
- [Config Hook Guide](../config_hook.md)
