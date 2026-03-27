# 初期管理者ユーザー作成ガイド

fast-domain では、認証を有効化した後に最初の管理者ユーザーを作成するための
運用導線として Invoke タスク `auth.create-admin` を提供します。

このガイドは 2026-03-27 時点の現行構成に合わせています。

## 概要

`auth.create-admin` は、次の用途のための初期化タスクです。

- 最初の管理者ユーザーを安全に作成する
- `config.auth.default_admin_*` の設定値を使って作成する
- 認証有効化後の手動 bootstrap を統一する

Poetry script の `create-admin` は廃止されました。現在の正規導線は Invoke のみです。

## 基本的な使い方

### 1. 認証を有効化する

```python
# config_hook.py
from fast_domain.config import config

config.auth.enable = True
config.auth.secret_key = "your-secret-key-here"
```

### 2. 初期管理者を作成する

```bash
poetry run invoke auth.create-admin
```

このタスクは `config.auth.default_admin_*` を使ってユーザーを作成します。

### 3. ログイン確認

```bash
curl -X POST http://localhost:8110/auth/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=admin@localhost&password=admin123"
```

`/auth` は既定の `config.auth.base_path` です。変更している場合は読み替えてください。

## 設定項目

### `config.auth.default_admin_email`

- 型: `str`
- 既定値: `"admin@localhost"`
- 用途: `auth.create-admin` が作成する管理者ユーザーの email

```python
config.auth.default_admin_email = "dev@example.com"
```

### `config.auth.default_admin_password`

- 型: `str`
- 既定値: `"admin123"`
- 用途: `auth.create-admin` が使う平文パスワード。保存時にハッシュ化されます

```python
config.auth.default_admin_password = "mysecurepassword"
```

### `config.auth.default_admin_role`

- 型: `str`
- 既定値: `"admin"`
- 用途: `auth.create-admin` が作成するユーザーの role

```python
config.auth.default_admin_role = "admin"
```

## 実装位置

現在の構成は次のとおりです。

- スクリプト本体: `src/fast_domain/auth/scripts/create_admin.py`
- Invoke タスク: `src/fast_domain/auth/tasks/auth.py`
- Invoke 公開名: `auth.create-admin`

Python から直接使う場合は、次の import を使ってください。

```python
from fast_domain.auth.scripts.create_admin import create_admin_user
from repom.database import _db_manager

with _db_manager.get_sync_session() as session:
    create_admin_user(
        email="custom@example.com",
        password="custom-password",
        role="admin",
        is_superuser=True,
        session=session,
    )
    session.commit()
```

## エラーハンドリング

### 重複メールアドレス

```bash
poetry run invoke auth.create-admin
# Error: User with email 'admin@localhost' already exists.
```

### 認証が無効

```bash
poetry run invoke auth.create-admin
# Error: Authentication is not enabled. Set config.auth.enable = True in your config_hook.
```

### secret_key 未設定

`create_admin_user()` 自体は `config.auth.secret_key` を直接参照しませんが、
認証機能を正しく使うには `config.auth.secret_key` の設定が必要です。

## テストでの利用

テストコードでは、関数を直接呼んで構いません。

```python
from fast_domain.auth.scripts.create_admin import create_admin_user


def test_create_admin_in_test(db_test, test_config):
    test_config.auth.enable = True
    test_config.auth.secret_key = "test-secret-key"

    create_admin_user(
        email="test-admin@example.com",
        password="testpass123",
        role="admin",
        is_superuser=True,
        session=db_test,
    )
```

重要: テストでは必ず `session=db_test` を渡してください。これにより Transaction Rollback が維持されます。

## 関連ドキュメント

- [Authentication Guide](./README.md)
- [Testing Guide](../testing/README.md)
- [Lifecycle Hooks](../lifecycle_hooks_guide.md)

---

最終更新: 2026-03-27
