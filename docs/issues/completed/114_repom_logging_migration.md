# Issue: repom logging handler migration

## ステータス
- **作成日**: 2026-05-05
- **完了日**: 2026-05-05
- **優先度**: 中
- **複雑度**: 中

## 問題説明
repom の `make_timed_rotating_handler` を使って fast-domain のログ出力を日次ローテーションへ揃える方針は妥当だったが、当初は次の確認が必要だった。

- fast-domain の `log_file` default は `main.log` / `test.log` で、repom handler の base path 前提と合わなかった。
- fast-domain の `logging.py` は `logging.FileHandler` を直接生成していた。
- repom handler は公開されていたが、実装上はアクティブファイルが base path のままになり、移行メモが期待する `main_<YYYY-MM-DD>.log` と一致しなかった。
- fast-domain の logging guide は `main.log` と `config.log_file_path = ...` の例を含んでおり、computed property の実装と整合していなかった。
- 親アプリの `logging.basicConfig()` を優先する説明に対して、実装は `fast_domain` logger の handler のみを確認しており、root handler 設定時に default handler が追加されうる状態だった。

## 対応内容
- repom 側で active file も `<base>_<YYYY-MM-DD>.log` になる handler を実装した。
- fast-domain 側で repom handler 利用へ移行した。
- fast-domain の logging guide を日付付きファイル前提へ更新した。
- 親アプリの root logger handler を尊重する判定を追加した。

## 補足
その後、Issue #115 で `fast_domain.logging` wrapper 自体を削除し、fast-domain 内部は `repom.logging.get_logger` を直接使う方針へ変更した。

## 検証
- `poetry run pytest tests/unit_tests/test_logging.py tests/unit_tests/test_config_hook_standalone.py --no-cov -q`: 16 passed

## 関連ドキュメント
- `docs/guides/logging_guide.md`
- `submod/repom/docs/guides/features/logging_guide.md`
- `docs/issues/completed/115_remove_fast_domain_logging_wrapper.md`
