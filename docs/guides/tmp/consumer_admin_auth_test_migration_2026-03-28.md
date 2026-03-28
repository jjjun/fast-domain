# Consumer Project Admin Auth Test Migration

最終更新: 2026-03-28

このメモは、consumer project が `fast-domain` の admin 限定 API テストへ移行するときの参照用資料です。`mine-py` 側では、この文書を入口にして必要な guide へリンクしてください。

## 基本パターン

admin 限定 endpoint の route test では、次の 3 パターンを標準にします。

1. 未認証: `401`
2. 認証済み一般 user: `403`
3. 認証済み admin: `200` / `201`

## 標準 helper

auth テストでは、まず次の helper を使います。

- `auth_client_factory`
- `auth_api_client`
- `create_test_user_with_role(...)`
- `authenticated_request(...)`

## 最小例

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

## multipart upload の例

```python
def test_admin_only_upload(auth_api_client):
    admin_auth = create_test_user_with_role(auth_api_client, role="admin")

    response = authenticated_request(
        auth_api_client,
        "POST",
        "/files/upload",
        admin_auth["access_token"],
        files={"file": ("poster.png", b"bytes", "image/png")},
        data={"group": "anime"},
    )
    assert response.status_code == 200
```

## Bearer / Cookie 切替

backend の切替は `auth_client_factory(app, auth_config={...})` で行います。

- Bearer only: `{"enable_bearer": True, "enable_cookie": False}`
- Cookie only: `{"enable_bearer": False, "enable_cookie": True}`
- Bearer + Cookie: `{"enable_bearer": True, "enable_cookie": True}`

Bearer を使う test では `authenticated_request(...)` を使い、Cookie を使う test では login 後の client cookie をそのまま使います。

## Transaction Dependency を使う project

write endpoint が `repom.database.get_db_transaction` のような transaction dependency を使う場合は、`sync_db_session` と `transaction_dependency` を opt-in で指定します。

```python
from repom.database import get_db_transaction

client = auth_client_factory(
    app,
    sync_db_session=db_test,
    transaction_dependency=get_db_transaction,
)
```

この指定を使うと、project 側 `conftest.py` で auth helper を包むための重複 wrapper を減らせます。

## fast-domain 側の代表例

現在の admin 限定 endpoint の代表例は次です。

- `GET /info`
- `/assets/*`
- `/tasks*`
- `POST /files/upload`
- `GET /files/{path}`

対応する integration test をそのまま参照して、consumer project 側の最小例として流用できます。

## 参照先一覧

認証系のテストや開発で使う主な資料は次です。

- 全体の auth 仕様:
  [`docs/guides/auth/README.md`](../auth/README.md)
- テスト全体の入口:
  [`docs/guides/testing/README.md`](../testing/README.md)
- Info API の auth 方針:
  [`docs/guides/info/README.md`](../info/README.md)
- assets API の auth 方針:
  [`docs/guides/assets/README.md`](../assets/README.md)
- Tasks API の auth 方針:
  [`docs/guides/invoke/api.md`](../invoke/api.md)
- files API の auth 方針:
  [`docs/guides/files/README.md`](../files/README.md)

## 参照すべきテスト実例

- Info の auth test:
  [`tests/integration_tests/test_info_auth_routes.py`](../../../tests/integration_tests/test_info_auth_routes.py)
- assets の auth test:
  [`tests/integration_tests/assets/test_asset_auth_routes.py`](../../../tests/integration_tests/assets/test_asset_auth_routes.py)
- Tasks の auth test:
  [`tests/integration_tests/invoke/test_invoke_auth_routes.py`](../../../tests/integration_tests/invoke/test_invoke_auth_routes.py)
- files upload / serve の auth test:
  [`tests/integration_tests/test_file_upload_routes.py`](../../../tests/integration_tests/test_file_upload_routes.py)

## mine-py 側での使い方

`mine-py` 側の独自資料には、最低限次のリンクを載せる想定です。

- auth の基本仕様:
  `docs/guides/auth/README.md`
- test の書き方:
  `docs/guides/testing/README.md`
- transaction dependency を使う project 向け指定:
  `sync_db_session` / `transaction_dependency`
- 参考にする実例テスト:
  上記の integration test 一式

必要なら、このメモは今後 `tmp/` から正式 guide へ昇格させます。
