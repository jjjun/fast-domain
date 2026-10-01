# Fast Domain Testing Guide - Basic Testing

このページは、fast-domain の基本的なテスト方針をまとめたものです。  
まずは Unit Test と Integration Test の切り分け、fixture の使い分け、factory の扱いを確認してください。

## テストの分類

### Unit Test

目的:

- 個々の関数や service のロジックを検証する
- 外部依存なしで素早く失敗箇所を特定する

向いている対象:

- CRUD デコレータの分岐
- repository 呼び出し前後の整形
- serializer の出力
- validation
- 例外変換

### Integration Test

目的:

- 実際の DB や API 契約を含む統合動作を確認する

向いている対象:

- CRUD の永続化
- endpoint request / response
- DB 制約
- file upload
- relation / cascade

## fixture の使い分け

### `db_test`

- sync DB 統合テスト用
- Transaction Rollback によりテスト間が分離される
- 下流プロジェクトでは `repom.testing.create_test_fixtures()` を使い、
  `model_loader` に各テストが使うモデルをすべて import する関数を渡して作成する
- アプリ実行時にテーブルは作成されない。fixture がテスト用エンジンを manager に bind し、
  ロード済みモデルのテーブルを作成する。設定例は
  [Testing README の fixture recipe](./README.md#database-fixtures-in-a-downstream-project) を参照

### `async_db_test`

- async DB 統合テスト用
- async repository や auth の async 依存で使う
- 下流プロジェクトでは `repom.testing.create_async_test_fixtures()` で作成する
- `db_test` と同じ `model_loader` / manager binding の要件がある

Transaction Rollback は `db_test` / `async_db_test` セッション経由の変更に適用されます。
session-less な書き込みデコレータは fast-domain の再利用 transaction で commit するため、
これらの fixture の rollback 対象外です。テスト対象 endpoint に対応する
`session = Depends(get_db_session)` または `session = Depends(get_async_db_session)` を宣言してください。

### `test_config`

- config 依存テスト用
- この repo の `tests/conftest.py` にある repo-local fixture で、`fast_domain.testing`
  からは export されない
- テスト用のデフォルト設定を適用し、テスト後に次の 5 フィールドだけを復元する:
  `model_locations` / `model_excluded_dirs` / `allowed_package_prefixes` /
  `model_import_strict` / `auth`。それ以外の `config` フィールドを変更した場合は、
  テスト側で元に戻す

### `auth_client_factory`

- 認証付き TestClient を組み立てる
- sync repository 前提のテストと相性がよい

## factory の使い方

現在の `tests/factories.py` では、主に `build()` / `build_batch()` ベースでデータを作ります。

- `TaskFactory.build()`
- `UserFactory.build()`
- `ProductFactory.build()`

auth User モデルが必要な場合:

- `UserFactory.with_password(...)`
- `UserFactory.build_batch_with_password(...)`

## デコレータテストの考え方

デコレータのテストでは、現行 API に合わせて repository class を渡します。

例:

```python
from unittest.mock import MagicMock


def test_optional_result_shape():
    repo = MagicMock()
    # 実際のテストでは create_repository_instance の差し替えや
    # エンドポイント側の公開 contract を検証する
```

古い `@create_endpoint()` 単独呼び出しや、`result.value` / `result.error` を前提にした例は現行実装の基準ではありません。

## API テスト

FastAPI endpoint が `Depends(get_db_session)` を使う場合は、`fast_domain.testing.create_test_client()` や `test_client_factory` を使って `db_test` を共有します。

```python
from fast_domain import create_app
from fast_domain.testing import create_test_client


def test_api(db_test):
    app = create_app(routers=[...])
    client = create_test_client(app, db_test)
    response = client.get("/items")
    assert response.status_code == 200
```

## ベストプラクティス

### Mock を優先する場面

- DB 自体を検証したいわけではない
- エラー条件を狙って再現したい
- service の分岐だけを見たい

### 実 DB を使う場面

- DB 制約や relation を確認したい
- endpoint 契約を実データで見たい
- rollback や transaction の前提を確認したい

### 旧情報に注意

- `docs/guides/testing_guide.md` は旧パス
- 現在のテスト入口は `docs/guides/testing/README.md`
- 現行の auth / testing helper 名は `tests/conftest.py` と `src/fast_domain/testing/`
  を参照する。`testing` は単一モジュールではなくパッケージで、`auth.py` / `clients.py` /
  `fixtures.py` / `requests.py` / `users.py` に分かれている

## 関連ドキュメント

- [Testing README](./README.md)
- [Async Testing](./async_testing.md)
- [Assets Testing](./assets_testing.md)
- [Repository Pattern Guide](../repository_pattern_guide.md)

Last updated: 2026-03-28
