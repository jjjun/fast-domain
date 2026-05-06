# Issue: invoke の `_Tee` が `isatty()` を持たず TTY 配下でも色が無効化される

## ステータス

- **作成日**: 2026-05-06
- **完了日**: 2026-05-06
- **優先度**: 中
- **複雑度**: 低

## 問題

`poetry run invoke auth.doctor` を TTY から実行しても、`TrackedExecutor` の
`capture_io(tee=True)` が `sys.stdout` を `_Tee` に差し替えるため、
`should_use_color()` が `isatty()` を検出できず、ANSI color が無効化されていた。

## 対応内容

- `src/fast_domain/invoke/io_capture.py` の `_Tee` に `isatty()` を追加し、元 stream の結果へ委譲した。
- `_Tee.fileno()` も元 stream へ委譲するよう追加した。
- `_Tee` の write/flush/isatty/fileno の単体テストを追加した。
- `should_use_color()` が `_Tee` 経由でも元 stream の TTY 状態を読む回帰テストを追加した。

## 検証

- `poetry run pytest tests/unit_tests/invoke/test_io_capture.py tests/unit_tests/cli/test_formatting.py -q`
  - 16 passed
- `poetry run pytest tests/unit_tests/invoke/test_io_capture.py tests/unit_tests/cli/test_formatting.py tests/unit_tests/test_routes.py tests/unit_tests/test_auth_schemas.py -q`
  - 48 passed
- `poetry run invoke auth.doctor`
  - ok

## 関連ファイル

- [src/fast_domain/invoke/io_capture.py](../../../src/fast_domain/invoke/io_capture.py)
- [src/fast_domain/cli/formatting.py](../../../src/fast_domain/cli/formatting.py)
- [tests/unit_tests/invoke/test_io_capture.py](../../../tests/unit_tests/invoke/test_io_capture.py)
- [tests/unit_tests/cli/test_formatting.py](../../../tests/unit_tests/cli/test_formatting.py)
