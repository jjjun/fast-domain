# Proposal #029: repom の config_hook 互換レイヤーを削除する

## Metadata

| Item | Value |
|------|---|
| ID | 029 |
| Target package | `repom` |
| Type | `migration / cleanup / contract` |
| Status | `implemented` |
| Created | 2026-05-18 |
| Updated | 2026-05-18 |

---

## Summary

`repom._.config_hook` は、`basekit.config_hook` への互換 re-export として残っていた。現在 `repom` は fast-domain 以外では利用されておらず、fast-domain 側はすでに `basekit.config_hook` を直接利用している。

このため、`repom` 内部の config hook import を `basekit.config_hook` に統一し、`repom._.config_hook` を削除した。config hook の入口を `basekit` に一本化することで、repom と fast-domain の設計差分を減らし、`basekit` が共通基盤であることを明確にした。

---

## Background

Proposal #027 では、既存 consumer を壊さないために `repom._.config_hook` を `basekit.config_hook` の互換 re-export として残す方針にした。

しかし、その後の整理で次の状態になった。

- `basekit` は public GitHub repository として作成済み
- `repom` は `basekit` を GitHub direct dependency として参照済み
- fast-domain は `basekit.config_hook` を直接 import 済み
- fast-domain 内部 logging も `basekit.logging` 直接利用へ移行済み
- 現時点で `repom` は fast-domain 以外では使われていない

この前提では、`repom._.config_hook` を互換 API として残す必要性は低い。むしろ config hook の入口が `repom._.config_hook` と `basekit.config_hook` の 2 系統に見え、今後の判断を曖昧にする。

---

## Current state and problem

### Previous state

`repom/repom/_/config_hook.py` は次のような互換 re-export になっていた。

```python
from basekit.config_hook import (
    Config,
    ConfigHookLoadError,
    get_config_from_hook,
    load_hook_function,
)
```

一方で、`repom/repom/config.py` は互換レイヤー経由で import していた。

```python
from repom._.config_hook import Config, get_config_from_hook
```

`repom` の unit test も `repom._.config_hook` を直接検証していた。

### Implemented state

`repom/repom/config.py` は `basekit.config_hook` を直接 import する。

```python
from basekit.config_hook import Config, get_config_from_hook
```

`repom/repom/_/config_hook.py` は削除済み。`ConfigHookLoadError` を直接扱う場合も `basekit.config_hook` から import する。

### Problem

- `basekit` に移したはずの config hook が、repom 内部ではまだ `repom._.config_hook` 経由に見える
- fast-domain は `basekit.config_hook` 直接利用、repom は互換 import という差分が残る
- `repom._.config_hook` を残すと、今後の consumer が古い入口を参照し続ける可能性がある
- 利用者が fast-domain に限られる現状では、互換維持よりも設計の単純化を優先できる

---

## Proposed change

### Proposal

`repom` 内部の config hook import を `basekit.config_hook` に統一した。

```python
from basekit.config_hook import Config, get_config_from_hook
```

そのうえで、`repom/repom/_/config_hook.py` を削除した。

tests は `basekit.config_hook` の挙動を検証する形へ更新した。`repom._.config_hook` の互換存在確認テストは削除した。

docs / README は、現行仕様として `basekit.config_hook` を案内する。過去の completed issue / historical proposal まで無理に書き換える必要はない。

### Non-goals

- `repom.logging` の互換 wrapper はこの proposal では削除しない
- `repom._` package 全体は削除しない
- repository pattern / ORM / Alembic 周辺は変更しない
- PyPI 公開方針や release policy は扱わない

---

## Impact

### Impact on repom

- `repom.config` は `basekit.config_hook` を直接参照する
- `repom._.config_hook` import は使えなくなる
- config hook の runtime 挙動は変わらない
- `basekit` dependency はすでに存在するため、新しい dependency は増えない

### Impact on fast-domain

- fast-domain はすでに `basekit.config_hook` を直接利用しているため、基本的にコード変更は不要
- `submod/repom` を更新する必要がある
- fast-domain 側では `rg "repom\\._\\.config_hook|from repom\\._\\.config_hook"` で利用が残っていないことを確認する

### Impact on mine-py

mine-py は今後 `basekit` へ移行する予定である。`repom._.config_hook` を経由する移行ルートは採用せず、最初から `basekit.config_hook` を直接利用する。

---

## Migration or rollout notes

1. `repom/repom/config.py` の import を `basekit.config_hook` に変更した
2. `repom/tests/unit_tests/test_config_hook.py` を `basekit.config_hook` import に変更した
3. `repom/repom/_/config_hook.py` を削除した
4. `repom` 内で次の検索結果が残らないことを確認する

```bash
rg "repom\._\.config_hook|from repom\._\.config_hook|import repom\._\.config_hook" .
```

5. `repom` の関連テストを実行する

```bash
uv run pytest tests/unit_tests/test_config_hook.py tests/unit_tests/test_logging.py
uv run ruff check repom/config.py tests/unit_tests/test_config_hook.py
```

6. `fast-domain/submod/repom` を更新する
7. fast-domain 側で関連テストを実行する

```bash
uv run pytest tests/unit_tests/test_config_hook_standalone.py tests/unit_tests/test_routes.py
rg "repom\._\.config_hook|from repom\._\.config_hook|import repom\._\.config_hook" src tests
```

---

## Related files

- `repom/repom/config.py`
- `repom/tests/unit_tests/test_config_hook.py`
- `fast-domain/src/fast_domain/config.py`
- `fast-domain/docs/issues/active/149_extract_shared_infra_to_standalone_package.md`
- `fast-domain/docs/proposals/027_repom_adopt_basekit_shared_infra.md`
- `fast-domain/docs/proposals/028_mine_py_migrate_shared_infra_to_basekit.md`

---

## Discussion log

### 2026-05-18

- `repom._.config_hook` は互換 re-export として残していた
- 現在 `repom` は fast-domain 以外では使われていないことを確認
- fast-domain はすでに `basekit.config_hook` を直接利用している
- 互換維持よりも `basekit` への一本化を優先する方針に変更

### 2026-05-18 - implemented

- `repom/repom/config.py` を `basekit.config_hook` 直接 import に変更
- `repom/repom/_/config_hook.py` を削除
- `repom/tests/unit_tests/test_config_hook.py` を `basekit.config_hook` import に変更
- repom docs / README を `basekit.config_hook` 前提へ更新
- implementation commit: `13920d4 Use basekit config hook directly`
- docs commit: `199e63c Update config hook documentation for basekit`

---

## Decision

- Decision: Implemented
- Date: 2026-05-18
- Related commits:
  - `13920d4 Use basekit config hook directly`
  - `199e63c Update config hook documentation for basekit`
