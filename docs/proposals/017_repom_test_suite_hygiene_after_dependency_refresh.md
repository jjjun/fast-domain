# Proposal #017: repom test suite hygiene after dependency refresh

## Metadata

| Item | Value |
|------|---|
| ID | 017 |
| Target package | `repom` |
| Type | `bugfix` |
| Status | `proposed` |
| Created | 2026-05-07 |
| Updated | 2026-05-07 |

---

## Summary

repom dependency refresh の確認中に、full pytest の完走を妨げる test suite
hygiene 問題が 2 件見つかった。

1 つ目は、library である repom に tracked Alembic migration file が残っており、
「repom は migration file を持たない」という external project simulation test
に反している点。2 つ目は、PostgreSQL integration test が module import 時に
global config を `postgres` に変更し、PostgreSQL 未起動環境で unrelated tests
まで PostgreSQL 接続へ向かわせる点。

---

## Background

[Proposal #015](./015_repom_dependency_update_notes.md) の dependency refresh は
完了した。`poetry check --lock` と `poetry show --outdated --top-level` は
clean になり、fast-domain 側の focused integration も通過している。

一方で、repom の full `poetry run pytest` は環境または既存 fixture 由来の問題で
完走できていない。これらは dependency update そのものとは別の修正テーマとして
扱う。

---

## Current state and problem

### Current state

- `submod/repom/alembic/versions/dbdcc59b0b68_comment.py` が tracked file として存在する。
- `tests/integration_tests/external_project_simulation/test_alembic_external_project.py::test_repom_has_no_migration_files`
  は、repom library が migration file を持たないことを期待している。
- `tests/integration_tests/test_postgres_integration.py` は module import 時点で
  `config.db_type = 'postgres'` を実行する。
- repom の session-scoped `setup_database_tables` fixture は global config の
  `db_type` を見て engine を作る。
- PostgreSQL container が起動していない環境では、full pytest が
  `localhost:5432/repom_test` への接続 timeout で止まる。

### Problem

#### Migration file left in library

repom は library であり、migration files は consuming application 側に置く設計に
なっている。tracked migration file が残っていると、external project simulation
test が失敗し、consumer project に不要な migration history を混ぜるリスクがある。

#### PostgreSQL test mutates global config at import time

PostgreSQL 専用 test が import 時に global config を書き換えるため、pytest の
collection order / fixture setup によっては PostgreSQL 専用ではない tests まで
PostgreSQL backend 前提で動き始める。

これにより、PostgreSQL が未起動のローカル/CI 環境では、skip されるべき専用 test
ではなく session fixture の setup timeout として失敗する。

---

## Proposed change

### Proposal

- `alembic/versions/dbdcc59b0b68_comment.py` を削除する。
- `alembic/versions/.gitkeep` は残し、versions directory 自体は保持する。
- PostgreSQL integration test から import-time global mutation を外す。
- PostgreSQL 専用 tests は marker / fixture / explicit environment gate で局所化する。
- PostgreSQL 未起動時は短時間で skip するか、PostgreSQL 専用 command でのみ実行する。
- SQLite default の full pytest が PostgreSQL container なしで完走できるようにする。
- PostgreSQL backend を検証する場合は、別 command と前提条件を docs / test output
  に明記する。

### Non-goals

- repom の PostgreSQL support 自体を削除しない。
- consuming application 側の migration strategy は変更しない。
- fast-domain の DB contract は変更しない。

---

## Impact

### Impact on target package

- repom full pytest が dependency refresh 後の regression check として使いやすくなる。
- PostgreSQL integration tests の実行条件が明確になる。
- repom package artifact から library-owned migration file が消える。

### Impact on fast-domain

- fast-domain 側の direct code change は不要。
- repom 更新後は fast-domain で `poetry check --lock` と DB/config focused tests を
  再実行する。

---

## Migration or rollout notes

Suggested rollout order:

1. `alembic/versions/dbdcc59b0b68_comment.py` を削除する。
2. PostgreSQL integration test の import-time `config.db_type = 'postgres'` を
   fixture または marker guarded setup に移す。
3. PostgreSQL 未起動時の skip / failure policy を決める。
4. `CONFIG_HOOK` と `EXEC_ENV=test` を明示し、SQLite default の `poetry run pytest`
   を実行する。
5. PostgreSQL container を起動した環境で PostgreSQL integration tests を実行する。
6. fast-domain 側で repom 連携 focused tests を実行する。

---

## Related files

- `submod/repom/alembic/versions/dbdcc59b0b68_comment.py`
- `submod/repom/alembic/versions/.gitkeep`
- `submod/repom/tests/integration_tests/external_project_simulation/test_alembic_external_project.py`
- `submod/repom/tests/integration_tests/test_postgres_integration.py`
- `submod/repom/tests/conftest.py`
- `submod/repom/docs/guides/testing/README.md`
- `fast-domain/docs/proposals/015_repom_dependency_update_notes.md`

---

## Discussion log

### 2026-05-07

- repom dependency refresh itself is considered complete.
- `submod/repom`: `poetry check --lock` passed.
- `submod/repom`: `poetry show --outdated --top-level` produced no output.
- `submod/repom`: `poetry install --all-extras` installed optional backend deps.
- `submod/repom`: full `poetry run pytest` without PostgreSQL failed by
  PostgreSQL connection timeout.
- `submod/repom`: SQLite-oriented run excluding PostgreSQL integration reached
  `30 passed` and then failed because `dbdcc59b0b68_comment.py` exists.
- fast-domain focused integration after repom update passed with `94 passed`.

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
