# Fast Domain Testing Guide

このディレクトリは、fast-domain のテスト方針の入口です。  
テストを書くときは、このファイルを最初に読んでください。

## 読み順

1. まずこの `README.md` を読む
2. 基本方針を確認するために [Basic Testing](./basic_testing.md) を読む
3. async repository / async service を扱う場合は [Async Testing](./async_testing.md) を読む
4. `fast_domain.assets` を触る場合は [Assets Testing](./assets_testing.md) を読む

## 何を判断するためのガイドか

このガイド群では、主に次を判断します。

- Unit Test と Integration Test のどちらを書くべきか
- `db_test` と `async_db_test` のどちらを使うべきか
- `test_config` や `auth_client_factory` を使うべきか
- auth を含むテストで sync / async をどう揃えるか
- assets の責務分離に沿って、どの層をテストするか

## クイックルール

### Unit Test を使う場面

- デコレータや service の分岐
- serializer の出力
- validation ロジック
- duplicate check や identity 正規化
- 例外変換やエラーハンドリング

### Integration Test を使う場面

- 実 DB 永続化
- endpoint の request / response 契約
- file upload
- purge / restore
- 関連モデルや cascade の確認

## よく使う fixture

- `db_test`
  - sync DB の統合テスト
- `async_db_test`
  - async DB の統合テスト
- `test_config`
  - config 依存のテスト
- `auth_client_factory`
  - 認証付き TestClient を複数作る
- `auth_api_client`
  - 認証付きの基本クライアント

## 実装上の注意

- auth を含むテストでは、sync / async のセッションを混在させない
- `create_db_test_users_sync()` は sync repository 前提
- `create_db_test_users()` は async repository 前提
- `docs/guides/testing_guide.md` は旧パスであり、現在の入口はこの `README.md`

## 実行コマンド

```bash
poetry run pytest -v
poetry run pytest --cov
poetry run pytest tests/unit_tests/ -v
poetry run pytest tests/integration_tests/ -v
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov
```

## 関連ドキュメント

- [Basic Testing](./basic_testing.md)
- [Async Testing](./async_testing.md)
- [Assets Testing](./assets_testing.md)
- [Decorators Guide](../decorators/README.md)
- [repom Testing Guide](../../../submod/repom/docs/guides/testing/README.md)

Last updated: 2026-03-28
