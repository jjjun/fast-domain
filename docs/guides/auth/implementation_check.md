# Authentication Implementation Check

この文書は、auth 実装の現状確認ポイントをまとめたものです。最終更新: 2026-03-28

## 実装構成

### core auth
- User model: `src/fast_domain/auth/models.py`
- schema: `src/fast_domain/auth/schemas.py`
- backend: `src/fast_domain/auth/backend.py`
- manager: `src/fast_domain/auth/manager.py`
- API: `src/fast_domain/auth/api/routes.py`
- decorators: `src/fast_domain/auth/decorators.py`
- dependencies: `src/fast_domain/auth/dependencies.py`

### default admin 作成
- script 本体: `src/fast_domain/auth/scripts/create_admin.py`
- Invoke task: `src/fast_domain/auth/tasks/auth.py`
- Invoke 名: `auth.create-admin`
- guide: [default_user_creation.md](./default_user_creation.md)

補足:
- Poetry script の `create-admin` は現状使わない
- 旧 `src/fast_domain/scripts/create_user.py` は現行入口ではない

## AuthConfig の実装参照
設定定義は `src/fast_domain/auth/config.py` にありますが、運用時は実際に参照されている項目を優先して判断します。

### 現在の主要設定
- `auth.enable`
- `auth.secret_key`
- `auth.algorithm`
- `auth.access_token_expire_minutes`
- `auth.enable_bearer`
- `auth.enable_cookie`
- `auth.cookie_name`
- `auth.cookie_secure`
- `auth.cookie_httponly`
- `auth.cookie_samesite`
- `auth.default_user_role`
- `auth.allow_user_registration`
- `auth.default_admin_email`
- `auth.default_admin_password`
- `auth.default_admin_role`
- `auth.base_path`

### 定義はあるが主要 runtime 切替としては未整理
- `auth.backend`
- `auth.enable_rbac`
- `auth.require_email_verification`
- `auth.user_model_location`
- `auth.password_hash_scheme`

これらは guide で「現行の有効設定」と断定せず、コード参照前提で扱うこと。

## decorator / dependency の現状
- `require_auth()` は認証済みユーザーを要求する
- `require_role(...)` は認証済みかつ必要 role を満たすユーザーを要求する
- 内部実装は FastAPI dependency ベース
- endpoint に `current_user` 引数があれば自動注入される
- `current_user` 引数が無ければ check-only で動作する
- `get_optional_user` は認証任意の endpoint で `None` を返せる

## backend 初期化の現状
- auth backend は `configure_auth()` で再構成される
- `create_auth_router()` は router 構築時に `configure_auth()` を呼ぶ
- `create_auth_test_client()` も test 用 config 適用後に `configure_auth()` を呼ぶ
- そのため Bearer / Cookie の有効化設定は app 構築時・test 構築時の config に追従する

## feature declaration
auth feature の宣言対象:

- router: `fast_domain.auth.api`
- task package: `fast_domain.auth.tasks`
- model location: `fast_domain.auth`

`config.auth.enable = True` のとき、auth router と `auth.create-admin` が feature declaration 側で解決される前提で確認すること。

## テスト確認ポイント
主な auth テスト:

- `tests/unit_tests/test_auth_decorators.py`
- `tests/integration_tests/test_auth_decorator_crud_integration.py`
- `tests/integration_tests/test_cookie_auth.py`
- `tests/integration_tests/test_optional_auth.py`
- `tests/integration_tests/test_create_admin_command.py`

最低限の確認観点:
1. `require_auth()` が未認証で `401` を返す
2. `require_role(...)` が権限不足で `403` を返す
3. `current_user` 自動注入あり・なしの両パターンが通る
4. Bearer / Cookie の両 backend が保護 endpoint で使える
5. Cookie auth 関連テストに import-time 前提の skip が残っていない

## 関連ドキュメント
- [Authentication Guide](./README.md)
- [Default User Creation](./default_user_creation.md)
- [Testing Guide](../testing/README.md)
