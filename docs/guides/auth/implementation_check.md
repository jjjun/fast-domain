# 認証機能 実装チェック

このドキュメントは fast-domain の認証機能の実装位置と主要導線を確認するためのメモです。

最終更新: 2026-03-28

## 現行構成

### コア認証機能

- User モデル: `src/fast_domain/auth/models.py`
- スキーマ: `src/fast_domain/auth/schemas.py`
- backend: `src/fast_domain/auth/backend.py`
- manager: `src/fast_domain/auth/manager.py`
- routes: `src/fast_domain/auth/routes.py`
- decorators: `src/fast_domain/auth/decorators.py`

### 初期管理者ユーザー作成

- スクリプト本体: `src/fast_domain/auth/scripts/create_admin.py`
- Invoke タスク: `src/fast_domain/auth/tasks/auth.py`
- Invoke 公開名: `auth.create-admin`
- 関連ガイド: [default_user_creation.md](./default_user_creation.md)

注意:

- Poetry script の `create-admin` は廃止済み
- 旧 `src/fast_domain/scripts/create_user.py` は廃止済み

### AuthConfig の関連項目

- `auth.enable`
- `auth.user_model_location`
- `auth.secret_key`
- `auth.algorithm`
- `auth.access_token_expire_minutes`
- `auth.backend`
- `auth.enable_rbac`
- `auth.default_user_role`
- `auth.allow_user_registration`
- `auth.require_email_verification`
- `auth.default_admin_email`
- `auth.default_admin_password`
- `auth.default_admin_role`
- `auth.base_path`

現状の default admin 既定値:

- `auth.default_admin_email = "admin@localhost"`
- `auth.default_admin_password = "admin123"`
- `auth.default_admin_role = "admin"`

## 自動登録の前提

現在の auth feature は次を自動登録します。

- router: `fast_domain.auth`
- task package: `fast_domain.auth.tasks`
- model location: `fast_domain.auth`

このため `config.auth.enable = True` のとき、`auth.create-admin` は Invoke task discovery に載ります。

## テスト

主要な関連テスト:

- `tests/integration_tests/test_create_admin_command.py`
- `tests/unit_tests/tasks/test_auth_tasks.py`
- `tests/unit_tests/invoke/test_loader.py`
- `tests/unit_tests/test_config.py`

## 確認ポイント

次を満たしていれば現行構成と一致しています。

1. `poetry run invoke -l` に `auth.create-admin` が表示される
2. `fast_domain.auth.scripts.create_admin` から `create_admin_user()` を import できる
3. `pyproject.toml` に `create-admin` Poetry script が存在しない
4. `fast_domain.scripts.create_user` 参照がコードベースに残っていない

## 関連ドキュメント

- [Authentication Guide](./README.md)
- [Default User Creation](./default_user_creation.md)
- [Testing Guide](../testing/README.md)
