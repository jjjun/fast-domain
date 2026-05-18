# Proposal #027: repom adopt basekit shared infra

## Metadata

| Item | Value |
|------|---|
| ID | 027 |
| Target package | `repom` |
| Type | `migration / contract` |
| Status | `implemented` |
| Created | 2026-05-18 |
| Updated | 2026-05-18 |

---

## Summary

`repom` 内に同居していた config hook / logging の共通基盤を `basekit` package に切り出す。`repom` は `basekit` に依存し、既存 consumer を壊さないために `repom._.config_hook` と `repom.logging` を互換 re-export / wrapper として残す。

これにより、`repom` の責務を repository pattern / ORM utility に寄せつつ、fast-domain / mine-py / その他 Python project が ORM 非依存の共通基盤を直接利用できるようにする。

---

## Background

`repom._.config_hook` は `Config` 基底クラスと `CONFIG_HOOK` loader を持っていたが、これは repository pattern とは独立した仕組みである。`repom.logging` も日次ログ handler と logger 初期化を持っていたが、直接の repom 内部依存は `repom.config` から runtime 設定を読む部分に限られていた。

このままでは、共通基盤の修正が常に `repom` の修正として扱われる。また、ORM を使わない project でも config hook / logging だけを使いたい場合に、SQLAlchemy / Alembic などの依存を含む `repom` 全体を取り込む必要がある。

---

## Current state and problem

### Current state

`basekit` repository は作成済みで、初期実装は `main` に push 済み。

- repository: `https://github.com/jjjun/basekit.git`
- basekit commit: `ca97f2d Initial basekit package`

`repom` 側の migration branch も push 済み。

- branch: `codex/basekit-integration`
- commit: `aa16507 Use basekit for shared config and logging`
- PR: `https://github.com/jjjun/repom/pull/28`（merged）
- merge commit: `ad44f96 Merge pull request #28 from jjjun/codex/basekit-integration`

### Problem

`repom` の public import として以下が既に consumer に使われている。

```python
from repom._.config_hook import Config, get_config_from_hook
from repom.logging import get_logger
```

これを即座に削除すると fast-domain / mine-py 側の移行が一括変更になり、影響範囲が大きい。

---

## Proposed change

### Proposal

`repom` は `basekit` に依存する。

```toml
dependencies = [
  "basekit",
  ...
]
```

`repom._.config_hook` は `basekit.config_hook` の互換 re-export とする。

```python
from basekit.config_hook import (
    Config,
    ConfigHookLoadError,
    get_config_from_hook,
    load_hook_function,
)
```

`repom.logging` は logger namespace と `repom.config` 連携を維持する thin wrapper とする。

- `DateNamedDailyFileHandler` / `make_timed_rotating_handler` は `basekit.logging` から import
- `get_logger(name)` は従来通り `repom.{name}` logger を返す
- default file handler 設定は `basekit.logging.configure_default_logging()` に委譲
- SQLAlchemy logger 設定は `basekit.logging.configure_sqlalchemy_logging()` に委譲

### Non-goals

- repository pattern / ORM / Alembic 関連を `basekit` に移さない
- PostgreSQL / pgAdmin / Redis container config を `basekit` に移さない
- `repom.logging` の互換 API をこの proposal では削除しない

---

## Impact

### Impact on repom

- `basekit` が新しい runtime dependency になる
- `python-dotenv` は `basekit` 側の依存に移る
- config hook / logging の unit test は引き続き `repom` 側でも互換確認として残せる

### Impact on fast-domain

- `FastDomainConfig` は `basekit.config_hook.Config` を直接継承できる
- `repom.logging` import は互換 wrapper により短期的に維持できる
- `submod/repom` は `aa16507` 以降を参照する必要がある

### Impact on mine-py

- 短期的には `repom.logging` が動き続ける
- 中期的には `basekit` を直接 dependency に追加し、config hook / logging を段階移行できる

---

## Migration or rollout notes

1. `basekit` を public repository として push する
2. `repom` の PR #28 (`codex/basekit-integration`) を merge する（完了）
3. `fast-domain` の `submod/repom` を merge 後の `repom/main` に更新する（完了）
4. fast-domain / mine-py の direct import を段階的に `basekit` へ寄せる
5. `repom._.config_hook` 互換 re-export は Proposal #029 で削除済み
6. `repom.logging` wrapper の削除時期は別 issue で扱う

---

## Related files

- `basekit/src/basekit/config_hook.py`
- `basekit/src/basekit/logging.py`
- `repom/repom/logging.py`
- `fast-domain/src/fast_domain/config.py`

---

## Discussion log

### 2026-05-18

- package / repository 名を `basekit` に決定
- `py-` prefix は使わない方針に決定
- `basekit` repository は public として作成済み
- `basekit/main`, `repom/codex/basekit-integration`, `fast-domain/main` へ初期反映済み
- `repom` PR #28 を merge 済み

### 2026-05-18 - merge

- `repom` PR #28 を merge
- fast-domain の `submod/repom` を repom main merge commit `ad44f96` に更新

### 2026-05-18 - follow-up

- Proposal #029 により `repom._.config_hook` 互換 re-export は削除済み
- `repom.config` は `basekit.config_hook` を直接 import する
- implementation commit: `13920d4 Use basekit config hook directly`
- docs commit: `199e63c Update config hook documentation for basekit`

---

## Decision

- Decision: Implemented
- Date: 2026-05-18
- Related issue / PR: `https://github.com/jjjun/repom/pull/28`
