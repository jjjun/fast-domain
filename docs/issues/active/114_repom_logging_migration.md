# Issue: repom logging handler migration

## ステータス
- **作成日**: 2026-05-05
- **優先度**: 中
- **複雑度**: 中

## 問題説明
repom の `make_timed_rotating_handler` を使って fast-domain のログ出力を日次ローテーションへ揃える方針は妥当だが、現状の移行案をそのまま適用すると次の確認が必要。

- fast-domain の `log_file` default は `main.log` / `test.log` で、repom handler の base path 前提と合わない。
- fast-domain の `logging.py` は `logging.FileHandler` を直接生成している。
- repom handler は公開されているが、実装上はアクティブファイルが base path のままになり、移行メモが期待する `main_<YYYY-MM-DD>.log` と一致しない可能性がある。
- fast-domain の logging guide は `main.log` と `config.log_file_path = ...` の例を含んでおり、computed property の実装と整合していない。
- 親アプリの `logging.basicConfig()` を優先する説明に対して、実装は `fast_domain` logger の handler のみを確認しており、root handler 設定時に default handler が追加されうる。

## 期待される動作
fast-domain のデフォルトログ出力が repom と同じ命名・ローテーション・保持期間で動作する。

- 通常: `data/fast_domain/logs/main_<YYYY-MM-DD>.log`
- テスト: `data/fast_domain/logs/test_<YYYY-MM-DD>.log`
- 親アプリが logging を設定している場合は fast-domain の default handler を追加しない。

## 実装計画
1. repom handler の active file / rollover file / cleanup 対象の実挙動を先に確認し、必要なら repom 側を修正する。
2. `src/fast_domain/_/config_hook.py` の `log_file` default を `main` / `test` に変更する。
3. `src/fast_domain/logging.py` の file handler 生成を repom handler に寄せる。
4. 親アプリの root logging 設定を尊重する判定をテストで固定する。
5. `docs/guides/logging_guide.md` のファイル名・config hook 例を更新する。

## 完了基準
- fast-domain の unit test で default handler が repom handler になることを確認している。
- `log_file_path` が拡張子なし base path を返すことを確認している。
- 親アプリが root handler を設定済みの場合に fast-domain default handler が追加されないことを確認している。
- logging guide が現行挙動と一致している。

## 実装メモ

- `config.log_file` の default を `main` / `test` に変更する。
- `fast_domain.logging` の default file handler を `repom.logging.make_timed_rotating_handler()` に差し替える。
- 親アプリの root logger handler を検出し、fast-domain default handler を追加しないようにする。
- pytest の root logging capture handler は default handler 判定から除外する。

## 検証

- `poetry run pytest tests/unit_tests/test_logging.py tests/unit_tests/test_config_hook_standalone.py --no-cov -q`: 16 passed

## 関連ドキュメント
- `docs/guides/logging_guide.md`
- `docs/guides/config_hook.md`
- `submod/repom/docs/guides/features/logging_guide.md`
- `submod/repom/docs/guides/tmp/fast_domain_logging_migration.md`
