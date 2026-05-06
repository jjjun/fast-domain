# Proposal #015: repom dependency update notes

## Metadata

| Item | Value |
|------|---|
| ID | 015 |
| Target package | `repom` |
| Type | `migration` |
| Status | `proposed` |
| Created | 2026-05-06 |
| Updated | 2026-05-06 |

---

## Summary

fast-domain の dependency refresh は完了したが、local path dependency である
`submod/repom` には top-level outdated package が残っている。

`repom` は fast-domain とは別 package なので、この proposal では fast-domain
側で確認した残件と、repom 側で実施すべき検証観点を分離して記録する。

---

## Background

Issue #123 の調査で `submod/repom` でも `poetry show --outdated --top-level`
を実行し、複数の更新候補を確認した。

fast-domain は `repom = { path = "./submod/repom", develop = true }` として
参照しているため、repom 側の更新は fast-domain の database / repository /
config hook / optional backend integration に影響する可能性がある。

---

## Current state and problem

### Current state

`submod/repom` で確認した outdated top-level packages:

| package | current | latest | note |
| --- | ---: | ---: | --- |
| aiosqlite | 0.20.0 | 0.22.1 | optional async sqlite |
| asyncpg | 0.30.0 | 0.31.0 | optional async postgres |
| fastapi | 0.127.1 | 0.136.1 | dev/test integration |
| psycopg | 3.3.3 | 3.3.4 | optional postgres |
| pydantic | 2.12.5 | 2.13.3 | schema generation |
| pytest | 8.4.2 | 9.0.3 | dev/test |
| pytest-asyncio | 0.24.0 | 1.3.0 | async test behavior |
| pytest-sqlalchemy | 0.2.1 | 0.3.0 | db test fixtures |
| python-dotenv | 1.2.1 | 1.2.2 | config loading |
| redis | 5.3.1 | 7.4.0 | optional redis |
| requests | 2.32.5 | 2.33.1 | utility/client usage |
| sqlalchemy | 2.0.46 | 2.0.49 | repository core |

`poetry check --lock` は通るが、repom も Poetry 2 metadata deprecation warnings
を出している。

### Problem

repom の dependency update は fast-domain 内の lock refresh だけでは完結しない。
特に SQLAlchemy / pytest-asyncio / redis / optional postgres 周辺は、repom
自身のテストと fast-domain 連携テストの両方で確認する必要がある。

---

## Proposed change

### Proposal

- repom 側で dependency constraints と lock を更新する。
- repom 側でも Poetry metadata を PEP 621 形式へ移す。
- SQLAlchemy repository core、transaction fixture、async sqlite/postgres、
  redis optional integration、schema generation tests を重点的に確認する。
- repom 更新後、fast-domain で `poetry lock` を更新し直して連携テストを実行する。

### Non-goals

- fast-domain の repository API contract はこの proposal では変更しない。
- fast-domain 内で `submod/repom` の実装を直接修正することは、この proposal
  の完了条件ではない。

---

## Impact

### Impact on target package

- repom の dependency constraints / lock / metadata が変わる。
- pytest-asyncio 1.x への更新で async fixture behavior の確認が必要。
- redis 7.x へ更新する場合、optional redis helper の compatibility 確認が必要。

### Impact on fast-domain

- repom 更新を取り込む際に fast-domain の DB bootstrap、config hook、
  auth/assets/invoke の integration tests を再実行する必要がある。
- fast-domain 側では Issue #123 の dependency cleanup は完了済み。

---

## Migration or rollout notes

Suggested rollout order:

1. repom の dependency constraints と Poetry metadata を更新する。
2. repom の unit / integration tests を実行する。
3. fast-domain に repom 更新を取り込み、`poetry lock` を更新する。
4. fast-domain で DB / auth / assets / invoke 関連 tests を実行する。
5. 必要なら mine-py の lock refresh 前に repom 更新内容を共有する。

---

## Related files

- `submod/repom/pyproject.toml`
- `submod/repom/poetry.lock`
- `fast-domain/pyproject.toml`
- `fast-domain/poetry.lock`
- `fast-domain/docs/issues/completed/123_dependency_inventory_update_and_cleanup.md`
- `fast-domain/docs/proposals/014_mine_py_dependency_update_notes.md`

---

## Discussion log

### 2026-05-06

- fast-domain 側の dependency refresh は完了。
- repom 側の outdated package は別 package の更新作業として分離。
- fast-domain 側の `poetry show --outdated --top-level` は no output になった。

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
