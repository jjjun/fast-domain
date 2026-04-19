# Issue #031: repom reusable sync transaction API への移行

## ステータス
- **作成日**: 2026-03-19
- **完了日**: 2026-03-19
- **優先度**: 中
- **複雑度**: 中
- **状態**: 完了
- **最終更新**: 2026-03-19

## 背景

repom 側で `get_reusable_sync_transaction()` が追加され、`with` 文での同期トランザクション利用に対して public API が提供された。

移行ガイドでは、task / worker / CLI / batch 系の処理で private API (`_db_manager.get_sync_transaction()`) 依存を解消し、`get_reusable_sync_transaction()` へ置換することが推奨されている。

参考: `submod/repom/docs/guides/tmp/repom_reusable_sync_transaction_migration_guide_2026-03-19.md`

## 調査結果（fast-domain）

### 1. 本体コード（優先移行対象）

以下で `with _db_manager.get_sync_transaction()` もしくは同等の private 参照が確認された。

- `src/fast_domain/assets/tasks/assets.py`
  - `_execute_purge_assets`
  - `_execute_restore_assets`
  - `_execute_verify_assets`
  - `_list_deleted_assets`
- `src/fast_domain/invoke/manager.py`
  - `TaskLogManager._get_db_session()` が `_db_manager.get_sync_transaction()` を返す
- `src/fast_domain/endpoints/create.py`
  - sync wrapper の内部セッション分岐
- `src/fast_domain/endpoints/update.py`
  - sync wrapper の内部セッション分岐
- `src/fast_domain/endpoints/delete.py`
  - sync wrapper の内部セッション分岐

### 2. テストコード（追従対象）

`tests/` 配下でも `_db_manager.get_sync_transaction()` 直接利用が複数存在。

- `tests/unit_tests/invoke/test_tasklog_manager.py`
- `tests/unit_tests/invoke/test_invoke_executor.py`
- `tests/integration_tests/test_update_endpoint_internal_session.py`

## 問題点

1. private API 依存
- `_db_manager` への直接依存は、repom 内部実装変更への追従コストを上げる

2. transaction API の使い分けが曖昧
- `with` 文用途で public API が整備された後も private API 依存が残っている

## 期待される動作

- `with` 文で同期トランザクションを使う fast-domain 側コードは、原則 `from repom.database import get_reusable_sync_transaction` を利用する
- one-shot script で engine dispose を明示的に意図する場合のみ `get_standalone_sync_transaction()` を利用する
- FastAPI Depends 用 generator 契約（`get_db_session()` / `get_db_transaction()`）は現行方針を維持する

## 実装計画

1. 本体コードの置換
- `_db_manager.get_sync_transaction()` を `get_reusable_sync_transaction()` に置換
- 影響箇所: assets task, invoke manager, endpoint sync internal-session paths

2. import 整理
- `_db_manager` 参照が不要になったファイルで private import を削除

3. テストコード追従
- `_db_manager.get_sync_transaction()` を使うテストを public API 参照へ更新

4. 検証
- `poetry run pytest`（最低でも transaction 影響範囲のテスト）

## 完了基準

- [x] 本体コードで `with _db_manager.get_sync_transaction()` が残っていない
- [x] task/worker/CLI 相当の同期トランザクション利用が `get_reusable_sync_transaction()` に統一されている
- [x] FastAPI Depends 用 generator API の利用方針を崩していない
- [x] 影響テストが green

## 実施ログ（2026-03-19）

### 実装

- 本体コードの同期トランザクション利用を public API に置換
  - `src/fast_domain/assets/tasks/assets.py`
  - `src/fast_domain/invoke/manager.py`
  - `src/fast_domain/endpoints/create.py`
  - `src/fast_domain/endpoints/update.py`
  - `src/fast_domain/endpoints/delete.py`
- テストコードの追従置換
  - `tests/unit_tests/invoke/test_tasklog_manager.py`
  - `tests/unit_tests/invoke/test_invoke_executor.py`
  - `tests/integration_tests/test_update_endpoint_internal_session.py`

### 検証

- 実行コマンド（部分テスト）:
  - `poetry run pytest tests/unit_tests/invoke/test_tasklog_manager.py tests/unit_tests/invoke/test_invoke_executor.py tests/integration_tests/test_update_endpoint_internal_session.py -q`
  - 結果: `37 passed`
- 実行コマンド（アセット統合テスト）:
  - `poetry run pytest tests/integration_tests/assets/test_asset_purge_task.py tests/integration_tests/assets/test_asset_verification.py -q`
  - 結果: `8 passed`
- 全体テスト: `poetry run pytest` → passed（ユーザー確認済み）

### 追加対応（アセストテスト monkeypatch 修正）

`assets.tasks.assets` から `_db_manager` の直接 import を削除したことで、
既存テストの `monkeypatch.setattr` パスが旧シンボルを指し ImportError となった。
モック先を `get_reusable_sync_transaction` に更新して解消。


### 追加対応（アセットテスト monkeypatch 修正）

`assets.tasks.assets` から `_db_manager` の直接 import を削除したことで、
既存テストの `monkeypatch.setattr` パスが旧シンボルを指し ImportError となった。
モック先を `get_reusable_sync_transaction` に更新して解消した。

対象ファイル:
- `tests/integration_tests/assets/test_asset_purge_task.py`
- `tests/integration_tests/assets/test_asset_verification.py`

## 関連ドキュメント

- `submod/repom/docs/guides/tmp/repom_reusable_sync_transaction_migration_guide_2026-03-19.md`
- `submod/repom/repom/database.py`
