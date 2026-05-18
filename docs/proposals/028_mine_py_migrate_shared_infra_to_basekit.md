# Proposal #028: mine-py migrate shared infra to basekit

## Metadata

| Item | Value |
|------|---|
| ID | 028 |
| Target package | `mine-py` |
| Type | `migration / contract` |
| Status | `proposed` |
| Created | 2026-05-18 |
| Updated | 2026-05-18 |

---

## Summary

`mine-py` が `repom` 経由で利用している config hook / logging の共通基盤を、段階的に `basekit` 直接利用へ移行する。まずは `basekit` を dependency として追加し、config hook 系を `basekit.config_hook` に寄せる。logging は `repom.logging` 互換 wrapper が残る間に、namespace と handler 設定方針を決めてから移行する。

---

## Background

`basekit` は `Config` 基底クラス、`CONFIG_HOOK` loader、日次ログ handler などの ORM 非依存共通基盤を持つ standalone package として作成された。

`mine-py` は現在、fast-domain / repom を submodule または workspace dependency として取り込み、次のような古い import を利用している可能性がある。

```python
from repom.logging import get_logger
from repom._.config_hook import Config, get_config_from_hook
```

`repom._.config_hook` は Proposal #029 で削除済みであり、今後の移行先には使わない。`mine-py` でも `basekit` を直接依存に移すことで参照経路を短くし、ORM 非依存の共通基盤を明確に扱えるようにする。

---

## Current state and problem

### Current state

- `basekit` repository は public として作成済み
- `repom` は PR #28 で `basekit` 依存に移行済み
- `repom` は Proposal #029 で `repom._.config_hook` を削除し、`basekit.config_hook` 直接利用へ統一済み
- `fast-domain` は `basekit.config_hook` を直接利用し始めている
- `repom.logging` は互換 wrapper として残っている

### Problem

`mine-py` が `repom.logging` を共通 logging 基盤として使い続けると、repository / ORM を使わない箇所でも `repom` が共通基盤の入口に見えてしまう。

また、submodule が `mine-py/submod/fast-domain/submod/repom` のように入れ子になる運用では、config hook / logging だけを追いたいときの参照経路が長くなる。

---

## Proposed change

### Proposal

`mine-py` に `basekit` を dependency として追加する。

local workspace ではまず path dependency とする。

```toml
[tool.uv.sources]
basekit = { path = "../basekit", editable = true }
```

config hook 系は `basekit.config_hook` へ移行する。

```python
from basekit.config_hook import Config, get_config_from_hook
```

logging は次の順序で扱う。

1. 既存の `from repom.logging import get_logger` は repom 互換 wrapper により一時維持する
2. mine-py 側で logger namespace を `mine_py` にするか、既存の `repom.*` namespace を維持するか決める
3. 方針決定後、`basekit.logging.get_logger(..., logger_name="mine_py", log_file_path=...)` または mine-py thin wrapper へ移行する

### Non-goals

- mine-py の domain logic を `basekit` に移さない
- fast-domain assets / invoke / auth の public helper 移行とは分けて扱う
- `repom` dependency の削除はこの proposal の目的ではない

---

## Impact

### Impact on mine-py

- `basekit` が新しい dependency になる
- config hook の import 元が明確になる
- logging migration では logger name が変わる可能性があるため、ログ監視や運用手順の確認が必要

### Impact on fast-domain

- fast-domain 側の追加実装は不要
- mine-py が fast-domain 経由ではなく `basekit` を直接参照できるようになる

### Impact on repom

- `repom.logging` の互換期間中は mine-py の既存コードが動き続ける
- mine-py 移行完了後、互換 wrapper の削除タイミングを検討できる

---

## Migration or rollout notes

1. `basekit` を mine-py workspace に配置または dependency として追加する
2. config hook 系 import を `basekit.config_hook` に置換する
3. unit test で CONFIG_HOOK の missing module / missing function / non-callable の挙動を確認する
4. logging 利用箇所を一覧化する
5. logger namespace 方針を決める
6. logging import を段階的に置換する
7. repom 互換 wrapper に依存する箇所が残っていないか確認する

---

## Related files

- `basekit/src/basekit/config_hook.py`
- `basekit/src/basekit/logging.py`
- `mine-py/src/mine_py/config.py`
- `mine-py/src/_/ConfigHook.py`
- `mine-py/src/_/SlackClient.py`
- `mine-py/src/domains/**/services/*.py`
- `mine-py/src/domains/**/tasks/*.py`

---

## Discussion log

### 2026-05-18

- `basekit` を standalone public repository として作成
- `repom` は互換 wrapper を残す migration PR #28 を merge
- mine-py は `repom.logging` 互換があるうちに段階移行する方針とする

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
