# Proposal #016: fast-domain consumer dependency refresh notice

## Metadata

| Item | Value |
|------|---|
| ID | 016 |
| Target package | `fast-domain consumers` |
| Type | `migration` |
| Status | `proposed` |
| Created | 2026-05-06 |
| Updated | 2026-05-06 |

---

## Summary

fast-domain の dependency refresh / cleanup により、fast-domain を利用する
package 側へ通知すべき変更がいくつか発生した。

この proposal は `mine-py` に限らず、fast-domain を dependency として取り込む
package が lock refresh や CI/E2E を行うときの確認事項をまとめる。

---

## Background

Issue #123 で fast-domain の依存関係を更新し、不要な direct dependency と
Poetry metadata warnings を整理した。Issue #124 では Windows runtime E2E の
YouTube purge file-lock 問題を修正した。

fast-domain を使う downstream package が transitive dependency や runtime
behavior に暗黙依存している場合、取り込み時に小さな調整が必要になる可能性がある。

---

## Current state and problem

### Current state

- `python-jose` は fast-domain の direct dependency から削除済み。
- JWT 実装は `PyJWT` / `cryptography` を使う。
- `passlib` は削除済み。
- password hashing は FastAPI Users の現行 `pwdlib` based `PasswordHelper` を使う。
- `bcrypt 5.0.0` は `pwdlib` 経由で解決される。
- `arq` は optional extra として `fast-domain[arq]` で取得できる。
- `httpx` は main dependency にのみ残している。
- PEP 621 metadata へ移行済みで、`poetry check --lock` は warning/error なし。
- Windows の purge-enabled YouTube runtime E2E は Issue #124 の修正後に通過済み。

### Problem

consumer package が以下に該当する場合、fast-domain 更新の取り込み時に確認が必要:

- fast-domain 経由で `python-jose`, `passlib`, `bcrypt`, `arq` が入ることを前提にしていた。
- password hash を fast-domain helper 外で生成または検証している。
- Windows で fast-domain runtime E2E を実行している。
- `arq` worker / cron / enqueue を使うが、consumer 側で `arq` を明示していない。

---

## Proposed change

### Proposal

fast-domain consumer package へ次を通知する。

- `jose` を直接 import している場合は、consumer 側で `python-jose` を明示するか
  `PyJWT` / `cryptography` へ移行する。
- password hash を直接扱う場合は、`passlib.CryptContext` ではなく `pwdlib` または
  `fastapi_users.password.PasswordHelper` へ移行する。
- 既存の passlib-generated bcrypt / argon2 hash は fast-domain 側で検証互換を
  regression test 済み。ただし consumer 側が独自 hasher を使っている場合は
  login regression test を追加する。
- ARQ を使う consumer は `fast-domain[arq]` で install するか、consumer 側で
  `arq` を direct dependency として宣言する。
- Windows runtime E2E では `FAST_DOMAIN_SERVER_PORT` と `--base-url` を同じ
  non-excluded port に揃え、必要に応じて `PYTHONIOENCODING=utf-8` を設定する。
- YouTube / video / assets を使う consumer は、fast-domain 取り込み後に
  purge-enabled E2E を実行する。

### Non-goals

- consumer package の code をこの proposal で直接変更しない。
- fast-domain の public API contract を変更する提案ではない。

---

## Impact

### Impact on target package

- lock refresh で `passlib` が消え、`bcrypt 5.0.0` が入る可能性がある。
- `python-jose` を直接使う consumer は dependency 追加または JWT 実装移行が必要。
- `arq` を暗黙依存していた consumer は install extra / dependency declaration の
  修正が必要。
- Windows CI/E2E では port / encoding の明示が必要になる場合がある。

### Impact on fast-domain

- fast-domain 側の Issue #123 / #124 は完了済み。
- downstream 連携メモとしてこの proposal を維持する。

---

## Migration or rollout notes

Suggested consumer rollout order:

1. fast-domain revision を取り込み、lock を更新する。
2. `jose`, `passlib`, `CryptContext`, direct `bcrypt`, `arq` import を検索する。
3. auth login / token validation / password verification tests を実行する。
4. ARQ worker / cron / task enqueue を使う package は worker startup test を実行する。
5. assets / YouTube / video を使う package は purge-enabled runtime E2E を実行する。
6. Windows CI では port と encoding を明示する。

---

## Related files

- `fast-domain/pyproject.toml`
- `fast-domain/poetry.lock`
- `fast-domain/src/fast_domain/auth/manager.py`
- `fast-domain/src/fast_domain/assets/services/asset_purge_service.py`
- `fast-domain/docs/issues/completed/123_dependency_inventory_update_and_cleanup.md`
- `fast-domain/docs/issues/completed/124_youtube_e2e_windows_purge_file_lock.md`
- `fast-domain/docs/proposals/014_mine_py_dependency_update_notes.md`
- `fast-domain/docs/proposals/015_repom_dependency_update_notes.md`

---

## Discussion log

### 2026-05-06

- fast-domain dependency refresh completed.
- `poetry show --outdated --top-level` has no remaining output in fast-domain.
- `poetry run pip-audit` reported no known vulnerabilities.
- Full pytest and purge-enabled runtime E2E passed.
- This notice was created for consumer packages beyond the existing mine-py memo.

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
