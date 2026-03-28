# Fast Domain Testing Guide

fast-domain のテスト方針と、共通 fixture / helper の入口です。

## 読み順

1. この `README.md`
2. 基本的な CRUD / API テスト:
   [Basic Testing](./basic_testing.md)
3. async repository / async service を扱う場合:
   [Async Testing](./async_testing.md)
4. assets を扱う場合:
   [Assets Testing](./assets_testing.md)

## 最初に決めること

- Unit Test と Integration Test のどちらで確認するか
- `db_test` と `async_db_test` のどちらを使うか
- auth 付き API かどうか
- sync / async / mixed のどれか

## テスト種別

### Unit Test

単体のロジックを確認するときに使います。

- decorator
- service
- serializer
- validation
- duplicate check

### Integration Test

DB や API の接続を含めて確認するときに使います。

- endpoint の request / response
- DB 永続化
- file upload
- purge / restore
- 関連モデルの cascade

## 共通 fixture

- `db_test`
  - sync DB セッション
- `async_db_test`
  - async DB セッション
- `test_config`
  - テスト用 config
- `test_client_factory`
  - sync API 向け `TestClient`
- `api_client`
  - デフォルト app 向け client
- `auth_client_factory`
  - auth 有効な `TestClient` を作る factory
- `auth_api_client`
  - auth 有効なデフォルト app client

## Admin 限定 API の auth test

admin 限定 endpoint では、次の 3 パターンを標準にします。

- 未認証: `401`
- 認証済み一般 user: `403`
- 認証済み admin: `200` / `201`

主に使う helper:

- `create_auth_test_client()`
- `auth_client_factory`
- `auth_api_client`
- `create_test_user_with_role(...)`
- `authenticated_request(...)`

最小例:

```python
def test_admin_only_endpoint(auth_api_client):
    response = auth_api_client.get("/admin/endpoint")
    assert response.status_code == 401

    user_auth = create_test_user_with_role(auth_api_client, role="user")
    forbidden = authenticated_request(
        auth_api_client,
        "GET",
        "/admin/endpoint",
        user_auth["access_token"],
    )
    assert forbidden.status_code == 403

    admin_auth = create_test_user_with_role(auth_api_client, role="admin")
    allowed = authenticated_request(
        auth_api_client,
        "GET",
        "/admin/endpoint",
        admin_auth["access_token"],
    )
    assert allowed.status_code == 200
```

multipart upload の例:

```python
response = authenticated_request(
    auth_api_client,
    "POST",
    "/files/upload",
    admin_auth["access_token"],
    files={"file": ("poster.png", b"bytes", "image/png")},
    data={"group": "anime"},
)
```

## Bearer / Cookie 切替

auth backend の切替は `auth_client_factory(app, auth_config={...})` を使います。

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

## Transaction Dependency を使う project

consumer project の write endpoint が project 独自の transaction dependency を使う場合は、`sync_db_session` と `transaction_dependency` を明示して opt-in します。

```python
from repom.database import get_db_transaction

client = auth_client_factory(
    app,
    sync_db_session=db_test,
    transaction_dependency=get_db_transaction,
)
```

`create_auth_test_client(...)` でも同じ指定ができます。  
fast-domain 側が共通で面倒を見るのは auth 関連 dependency と DB session までで、project 固有の write transaction dependency は opt-in で追加する前提です。

## 補足

- auth を使う test では sync / async セッションのどちらを使うかを先に決める
- `create_db_test_users_sync()` は sync repository 向け
- `create_db_test_users()` は async repository 向け

## よく使うコマンド

```bash
poetry run pytest -v
poetry run pytest --cov
poetry run pytest tests/unit_tests/ -v
poetry run pytest tests/integration_tests/ -v
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov
```

## 関連ガイド

- [Basic Testing](./basic_testing.md)
- [Async Testing](./async_testing.md)
- [Assets Testing](./assets_testing.md)
- [Decorators Guide](../decorators/README.md)
- [Authentication Guide](../auth/README.md)
- [Consumer Project Admin Auth Test Migration](../tmp/consumer_admin_auth_test_migration_2026-03-28.md)
- [repom Testing Guide](../../../submod/repom/docs/guides/testing/README.md)

Last updated: 2026-03-28
