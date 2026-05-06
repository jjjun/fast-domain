# Issue: auth DynamicDependency 機構の置換検討と撤去

## ステータス

- **作成日**: 2026-05-06
- **完了日**: 2026-05-06
- **優先度**: 中
- **複雑度**: 高

## 背景

`src/fast_domain/auth/backend.py` は FastAPI Users の current user dependency を
`DynamicDependency` proxy class で包み、`configure_auth()` 時に signature を更新していた。
この設計は dependency override の対象が読み取りにくく、runtime dispatch と signature mutation の責務が
proxy object に集約されていた。

## 対応内容

- `DynamicDependency` class を削除した。
- `current_user` / `current_active_user` / `current_user_optional` を安定した module-level async function として定義した。
- `configure_auth()` で FastAPI Users の dependency callable を再構築し、安定関数の `__signature__` を同期する形に変更した。
- runtime dispatch は `_call_dependency()` に閉じ込め、signature 差し替え後に古い keyword が渡っても dependency callable の受理する引数だけへ絞るようにした。
- signature 同期と stale keyword filtering の単体テストを追加した。
- 既存の dependency override key は `get_current_active_user` などの安定関数のまま維持した。

## 検証

- `poetry run pytest tests/unit_tests/test_auth_backend.py tests/unit_tests/test_auth_decorators.py tests/integration_tests/test_optional_auth.py -q`
  - 24 passed
- `poetry run pytest tests/integration_tests/test_auth_integration.py tests/integration_tests/test_cookie_auth.py tests/integration_tests/test_auth_decorator_crud_integration.py -q`
  - 40 passed
- `poetry run invoke auth.status`
  - ok
- `poetry run invoke auth.doctor`
  - ok

## 備考

`poetry run ruff check ...` は実行を試みたが、この環境では `ruff` コマンドが未導入のため実行できなかった。

## 関連ファイル

- [src/fast_domain/auth/backend.py](../../../src/fast_domain/auth/backend.py)
- [src/fast_domain/auth/dependencies.py](../../../src/fast_domain/auth/dependencies.py)
- [tests/unit_tests/test_auth_backend.py](../../../tests/unit_tests/test_auth_backend.py)
