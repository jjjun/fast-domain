# 初期管理者ユーザー作成ガイド

fast-domain では、初期管理者ユーザー作成の正規導線として Invoke タスク `auth.create-admin` を提供します。

## 正規導線

```bash
poetry run invoke auth.create-admin
```

このタスクは、`config.auth.default_admin_*` を使って管理者ユーザーを作成します。

## 前提

```python
def hook_config(config):
    config.auth.enable = True
    config.auth.secret_key = "your-secret-key"
    return config
```

`config.auth.enable = True` でない場合、作成処理は失敗します。

## 参照される設定

- `config.auth.default_admin_email`
- `config.auth.default_admin_password`
- `config.auth.default_admin_role`

現在の `AuthConfig` の既定値は、`src/fast_domain/auth/config.py` を基準に確認してください。

現状の既定値:

- `default_admin_email = "admin@localhost"`
- `default_admin_password = "admin123"`
- `default_admin_role = "admin"`

## 実装位置

- スクリプト本体: `src/fast_domain/auth/scripts/create_admin.py`
- Invoke タスク: `src/fast_domain/auth/tasks/auth.py`
- 公開名: `auth.create-admin`

## 直接呼び出す場合

Python から直接呼ぶ場合:

```python
from fast_domain.auth.scripts.create_admin import create_admin_user

create_admin_user(
    email="admin@example.com",
    password="strong-password",
    role="admin",
)
```

注意:

- `create_admin_user()` 自体は関数引数にも default 値を持つ
- 一方、`auth.create-admin` タスクは `config.auth.default_admin_*` を参照する
- CLI / Invoke の挙動を確認したい場合は、関数の default 値ではなく config 側を見る

## テスト時の使い方

テストでは `session=db_test` を渡して使います。

```python
from fast_domain.auth.scripts.create_admin import create_admin_user


def test_create_admin(db_test, test_config):
    test_config.auth.enable = True
    test_config.auth.secret_key = "test-secret-key"

    create_admin_user(
        email="test-admin@example.com",
        password="testpass123",
        role="admin",
        session=db_test,
    )
```

## 関連ドキュメント

- [Authentication Guide](./README.md)
- [Implementation Check](./implementation_check.md)
- [Testing Guide](../testing/README.md)
