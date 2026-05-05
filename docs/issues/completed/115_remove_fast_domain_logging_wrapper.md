# Issue: remove fast-domain logging wrapper

## ステータス
- **作成日**: 2026-05-05
- **完了日**: 2026-05-05
- **優先度**: 中
- **複雑度**: 中

## 問題説明
repom の logging handler 修正と fast-domain 移行は完了したが、fast-domain 側にはまだ `fast_domain.logging` という独自 wrapper が残っていた。

この wrapper は repom の `make_timed_rotating_handler()` を使うものの、handler 初期化、root handler 判定、logger namespace、unit test を fast-domain 側に重複して持つ。今後 repom のロギングを主として使う方針では、この互換レイヤーは将来の負債になる。

## 対応内容
1. `src/fast_domain/logging.py` を削除した。
2. fast-domain 内部の `from fast_domain.logging import get_logger` を `from repom.logging import get_logger` に置換した。
3. fast-domain config の `log_path` / `log_file` / `log_file_path` を削除した。
4. `docs/guides/logging_guide.md` を repom logging 前提へ書き換えた。
5. wrapper 用 unit test を削除し、config から logging path が消えていることと `fast_domain.logging` が存在しないことを config test で固定した。

## 完了基準
- `src/fast_domain/logging.py` が存在しない。
- fast-domain 内部コードは `repom.logging.get_logger` を直接使う。
- fast-domain 独自の logging path 設定が存在しない。
- logging guide は repom guide を基準にしている。

## 検証
- `poetry run pytest tests/unit_tests/test_config_hook_standalone.py --no-cov -q`: 10 passed
- `poetry run pytest tests/unit_tests --no-cov -q`: 646 passed, 6 skipped
- `rg "from fast_domain\\.logging|import fast_domain\\.logging" src tests docs/guides`: 使用例としての import はなし（guide の禁止例のみ）

## 関連ドキュメント
- `docs/guides/logging_guide.md`
- `submod/repom/docs/guides/features/logging_guide.md`
- `docs/issues/completed/114_repom_logging_migration.md`
