# Proposal #009: repom logging active daily file handler

## Metadata

| Item | Value |
|------|---|
| ID | 009 |
| Target package | `repom` |
| Type | `bugfix / migration / contract` |
| Status | `implemented` |
| Created | 2026-05-05 |
| Updated | 2026-05-05 |

---

## Summary

repom の logging guide は、ログファイルを `<区分>_<YYYY-MM-DD>.log` 形式で日次ローテーションし、当日の active file も `main_2026-05-05.log` のような日付付きファイルに出力すると説明している。

今回、fast-domain でも repom の logging handler を利用してログ機能を統一するため、repom 側の `make_timed_rotating_handler()` の実挙動を guide と一致させた。その後、fast-domain 側の独自 logging wrapper も削除し、fast-domain 内部は `repom.logging.get_logger` を直接使う方針へ移行した。

この proposal は、repom 側へ今回の変更内容、意図、互換性、fast-domain 側の利用前提を共有するための文書である。

---

## Background

- fast-domain では従来 `logging.FileHandler` を直接生成し、`main.log` / `test.log` に出力していた。
- repom 側では `make_timed_rotating_handler()` が public API として追加され、`<区分>_<YYYY-MM-DD>.log` 形式のログ運用が guide に記載された。
- fast-domain の logging を repom に寄せることで、ログの命名、日次切替、保持期間を framework 間で統一できる。
- ただし調査時点では、repom の active file は `main_YYYY-MM-DD.log` ではなく base path の `main` に出力されていたため、guide と実装が一致していなかった。

この変更は fast-domain だけでは完結せず、repom の logging public API の契約確認が必要なため proposal として残す。

---

## Current state and problem

### Current state

変更前の repom `make_timed_rotating_handler(base_path)` は、内部で `TimedRotatingFileHandler(str(base_path), ...)` を生成していた。

そのため、`base_path="data/repom/logs/main"` の場合、起動中の active file は次のようになっていた。

```text
data/repom/logs/main
```

一方、repom guide と fast-domain 移行メモは次のファイル名を前提にしていた。

```text
data/repom/logs/main_2026-05-05.log
```

### Problem

- guide が説明する active file 名と実際の active file 名が一致しない。
- fast-domain 側で repom handler をそのまま使うと、`main_YYYY-MM-DD.log` ではなく `main` が作られる。
- `TimedRotatingFileHandler` の `suffix` / `namer` 調整だけでは active file 自体を日付付きにできない。
- consumer project がログ収集や運用監視で `*_YYYY-MM-DD.log` を前提にすると、当日ログを拾えない可能性がある。

---

## Proposed change

### Proposal

repom の `make_timed_rotating_handler(base_path, backup_count=30)` の公開 API は維持する。

内部実装は、日付付き active file を直接開く handler に変更する。

- `base_path=".../main"` の場合、当日は `.../main_YYYY-MM-DD.log` に出力する。
- emit 時に日付が変わったら stream を閉じ、新しい日付ファイルへ切り替える。
- `backup_count` を超える古い日付ログを削除する。
- `backup_count <= 0` の場合は古いログを削除しない。
- root logger にアプリ側 handler が設定済みの場合は、repom default handler を追加しない。
- pytest の capture handler は default handler 判定から除外し、unit test で default logging を検証できるようにする。

### Non-goals

- logging format の変更はしない。
- console handler の format / level は変更しない。
- SQLAlchemy logging の公開設定名は変更しない。
- structured logging や JSON logging は今回の範囲外とする。

---

## Impact

### Impact on target package

repom 側の変更:

- `repom.logging.DateNamedDailyFileHandler` を追加。
- `repom.logging.make_timed_rotating_handler()` が新 handler を返すように変更。
- `repom._.config_hook.Config.log_file_path` の説明を、repom の日次ログ handler 向け base path として更新。
- `docs/guides/features/logging_guide.md` の古い `main.log` 記述を修正。
- `tests/unit_tests/test_logging.py` で active file 名、日付切替、古いログ削除、root handler 尊重を検証。

互換性:

- `make_timed_rotating_handler(base_path, backup_count=30)` の呼び出し側 API は維持される。
- ただし実際に作成される active file が `base_path` そのものから `base_path_YYYY-MM-DD.log` に変わる。
- guide に沿った挙動への修正なので、運用上は breaking change ではなく bugfix として扱う。

### Impact on fast-domain

fast-domain 側の変更:

- `fast_domain.logging` を削除した。
- fast-domain 内部の logger import を `from repom.logging import get_logger` に統一した。
- fast-domain 独自の `config.log_path` / `config.log_file` / `config.log_file_path` を削除した。
- `docs/guides/logging_guide.md` を repom logging guide 基準へ更新した。

---

## Migration or rollout notes

repom 側:

- 変更は `origin/main` に反映済み。
- commit: `104b019 Fix dated logging handler`
- 既存の `data/repom/logs/main` ファイルがある環境では、新規ログは `main_YYYY-MM-DD.log` に出る。古い `main` は自動削除対象ではないため、必要に応じて手動整理する。
- `config.log_file` に `.log` を含めていた consumer は、`mine_py.log_YYYY-MM-DD.log` のようなファイル名になるため、拡張子なしの区分名へ移行する。

fast-domain 側:

- commit: `4a3b0af Use repom dated logging handler`
- follow-up: fast-domain logging wrapper を削除し、repom logging 直接利用へ移行
- fast-domain の submodule pointer は repom `104b019` を参照する。
- default logging の出力先と設定は repom logging guide に従う。

---

## Related files

- `submod/repom/repom/logging.py`
- `submod/repom/repom/_/config_hook.py`
- `submod/repom/tests/unit_tests/test_logging.py`
- `submod/repom/docs/guides/features/logging_guide.md`
- `submod/repom/docs/issue/active/057_logging_active_daily_file_handler.md`
- `src/fast_domain/_/config_hook.py`
- `tests/unit_tests/test_logging.py`
- `tests/unit_tests/test_config_hook_standalone.py`
- `docs/guides/logging_guide.md`
- `docs/issues/completed/114_repom_logging_migration.md`
- `docs/issues/completed/115_remove_fast_domain_logging_wrapper.md`

---

## Verification

repom logging unit:

```bash
poetry run pytest -c pyproject.toml submod/repom/tests/unit_tests/test_logging.py -q --no-cov
```

Result:

```text
9 passed
```

fast-domain logging / config unit:

```bash
poetry run pytest tests/unit_tests/test_logging.py tests/unit_tests/test_config_hook_standalone.py --no-cov -q
```

Result:

```text
16 passed
```

Diff hygiene:

```bash
git diff --check
```

Result:

```text
passed for repom and fast-domain
```

---

## Discussion log

### 2026-05-05

- fast-domain で repom logging 移行メモを確認した。
- repom の `make_timed_rotating_handler()` が active file を `main` として作ることを確認した。
- repom 側に Issue #057 を作成し、日付付き active file handler を実装した。
- fast-domain 側に Issue #114 を作成し、repom handler への移行を実装した。
- repom `main` に `104b019` を push 済み。

### 2026-05-05 follow-up

- fast-domain 側から `fast_domain.logging` wrapper を削除した。
- fast-domain 内部 logger import を `repom.logging.get_logger` へ統一した。
- fast-domain 独自の logging path config を削除した。
- fast-domain logging guide を repom logging guide 基準へ書き換えた。

---

## Decision

- Decision: Implemented
- Date: 2026-05-05
- Related issue:
  - repom: `docs/issue/active/057_logging_active_daily_file_handler.md`
  - fast-domain: `docs/issues/completed/114_repom_logging_migration.md`
  - fast-domain: `docs/issues/completed/115_remove_fast_domain_logging_wrapper.md`
- Related commits:
  - repom: `104b019 Fix dated logging handler`
  - fast-domain: `4a3b0af Use repom dated logging handler`
