# Issue: auth.doctor の `--color` option を削除する

## ステータス

- **作成日**: 2026-05-06
- **完了日**: 2026-05-06
- **優先度**: 低
- **複雑度**: 低

## 問題説明

`auth.doctor` は TTY 自動判定で対話端末の色付き表示ができるようになったため、
明示的に色付き表示を指定する `--color` option の必要性が薄くなった。

一方で、色を抑止する `--no-color` はログ取得、CI、出力貼り付け用途で引き続き有用である。
非 TTY で強制的に色付き表示したい場合は、既存の `FORCE_COLOR=1` または
`CLICOLOR_FORCE=1` で代替できる。

## 対応内容

- `src/fast_domain/auth/tasks/auth.py` の `doctor()` から `color` 引数と分岐を削除した。
- `--color` 前提の task tests を削除し、`--no-color` と TTY/env 判定のテストを維持した。
- auth guide / implementation check / mine-py proposal の現行記述から `--color` を削除した。
- auth guide の API 実装パスを package 化後の `src/fast_domain/auth/api/routes/` に更新した。

## 検証

- `poetry run pytest tests/unit_tests/tasks/test_auth_tasks.py tests/unit_tests/cli/test_formatting.py tests/unit_tests/invoke/test_io_capture.py -q`
  - 27 passed
- `poetry run invoke auth.doctor --no-color`
  - ok
- `poetry run invoke --help auth.doctor`
  - options に `--no-color` は残り、`--color` は表示されないことを確認

## 完了基準

- `auth.doctor` の invoke option から `--color` が消えている。
- `--no-color` が引き続き動作する。
- TTY/env ベースの色判定が引き続き動作する。
- 関連テストが green。

## 関連ドキュメント

- [docs/guides/auth/README.md](../../guides/auth/README.md)
- [docs/guides/auth/implementation_check.md](../../guides/auth/implementation_check.md)
- [#119 invoke の `_Tee` が `isatty()` を持たず TTY 配下でも色が無効化される](../completed/119_invoke_tee_missing_isatty_breaks_color_detection.md)
