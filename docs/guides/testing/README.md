# Fast Domain Testing Guide

この guide は fast-domain のテスト方針の入口です。
テストを書く前に、まずこのページでテストの層と使う fixture を確認してください。

## 読み順

1. まずこの `README.md` を読む
2. 基本方針を確認したい場合は [Basic Testing](./basic_testing.md) を読む
3. async repository / async service を触る場合は [Async Testing](./async_testing.md) を読む
4. `fast_domain.assets` を触る場合は [Assets Testing](./assets_testing.md) を読む

## 最初に決めること

この guide では、最初に次を決める前提です。

- Unit Test と Integration Test のどちらで扱うか
- `db_test` と `async_db_test` のどちらを使うか
- `test_config` や `auth_client_factory` が必要か
- auth を含むテストで sync / async のどちらを使うか
- assets 変更なら assets 専用ルールに従うか

## テストの層

### Unit Test

次のような内部契約を確認するときに使います。

- decorator や service の分岐
- serializer の出力
- validation ロジック
- duplicate check や identity の計算
- エラーハンドリング

### Integration Test

次のような実 DB や API 境界を確認するときに使います。

- DB 永続化
- endpoint の request / response
- file upload
- purge / restore
- 関連 model や cascade の挙動

## よく使う fixture

- `db_test`
  - sync DB を使うテスト
- `async_db_test`
  - async DB を使うテスト
- `test_config`
  - テスト専用 config を組み立てたいとき
- `auth_client_factory`
  - 認証付き TestClient を組みたいとき
- `auth_api_client`
  - 認証済み API クライアントが必要なとき

## auth 付き API テストの標準パターン

admin 限定 endpoint を test するときは、まず次の 3 パターンを揃えます。

- 未認証: `401`
- 認証済み user: `403`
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

multipart upload endpoint でも考え方は同じです。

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

Bearer / Cookie を切り替えたい場合は、`auth_client_factory(app, auth_config={...})` で backend 構成を test ごとに固定します。

## 注意点

- auth を使うテストでは sync / async セッションを混在させない
- `create_db_test_users_sync()` は sync repository 用
- `create_db_test_users()` は async repository 用
- 古い `docs/guides/testing_guide.md` ではなく、この `README.md` を入口として使う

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
- [repom Testing Guide](../../../submod/repom/docs/guides/testing/README.md)

Last updated: 2026-03-28
