# Proposal #013: mine-py に fast-domain auth runtime refactor を取り込む

## Metadata

| Item | Value |
|------|---|
| ID | 013 |
| Target package | `mine-py` |
| Type | `migration` |
| Status | `proposed` |
| Created | 2026-05-06 |
| Updated | 2026-05-06 |

---

## Summary

fast-domain 側で auth / invoke 周辺の follow-up として、以下を完了した。

- invoke `_Tee` の `isatty()` / `fileno()` 委譲追加
- `fast_domain.auth.api.routes` の endpoint 単位 package 分割
- auth backend の `DynamicDependency` 機構撤去

mine-py 側では、現時点の実コードに追加の import path 変更は不要と見込む。ただし fast-domain submodule 更新後に、auth dependency override、auth router 読み込み、`invoke auth.doctor` の表示を targeted test で確認する必要がある。

---

## Background

fast-domain の以下 issue 対応により、auth runtime の内部構造が整理された。

- `docs/issues/completed/119_invoke_tee_missing_isatty_breaks_color_detection.md`
- `docs/issues/completed/120_auth_api_routes_endpoint_split.md`
- `docs/issues/completed/121_auth_dynamic_dependency_removal.md`

これらは public endpoint contract の変更ではないが、mine-py は fast-domain を path dependency / submodule として利用しているため、取り込み時に以下の境界を確認する必要がある。

- auth router import path
- `fast_domain.auth.dependencies` から公開される dependency callable
- `app.dependency_overrides` で使う dependency key
- invoke task capture 配下の TTY/color 判定

---

## Current state and problem

### Current state

mine-py の実コードでは、主に以下の fast-domain auth API を使っている。

- `fast_domain.auth.dependencies.require_admin`
- `fast_domain.auth.dependencies.get_current_user_with_role`
- `fast_domain.auth.dependencies.get_current_active_user`
- `fast_domain.auth.dependencies.get_optional_user`
- `fast_domain.auth.dependencies.current_user`
- `fast_domain.auth.api.routes.create_auth_router`

確認時点では、旧 `fast_domain.auth.routes.create_auth_router` の利用は mine-py の実コードには残っていない。#012 で提案した test fixture import path の更新も取り込み済みと見なせる。

### Problem

fast-domain 側の変更は public API を維持しているが、mine-py 取り込み時には次の退行が起きないことを確認したい。

- `fast_domain.auth.api.routes.create_auth_router` が package 化後も import できること
- `get_current_active_user` などを dependency override key にしたテストが引き続き動くこと
- `current_user` を直接 `Depends(...)` している endpoint が FastAPI dependency signature の影響を受けないこと
- `poetry run invoke auth.doctor` が mine-py の `invoke.yaml` / `TrackedExecutor` 配下でも動くこと

---

## Proposed change

### Proposal

mine-py 側では次の順で取り込む。

1. `submod/fast-domain` を今回の fast-domain commit 以降へ更新する。
2. `poetry install` または lock 更新が必要な運用なら、mine-py の通常手順に従って依存解決を更新する。
3. auth router import の smoke check を行う。

```bash
poetry run python -c "from fast_domain.auth.api.routes import create_auth_router; print(create_auth_router)"
```

4. auth dependency 利用箇所の targeted tests を実行する。

```bash
poetry run pytest tests/domains/ani_dani/api tests/domains/ani_niconico/api tests/domains/ani_wiki/api -q
poetry run pytest tests/domains/ani_video tests/domains/ani_source tests/domains/trend tests/domains/infra tests/domains/finance -q
```

5. fast-domain auth ops の smoke check を mine-py 設定で実行する。

```bash
poetry run invoke auth.status
poetry run invoke auth.doctor --expected-issuer mine-api --expected-audience mine-dashboard
```

6. もし `current_user` の直接利用箇所で dependency signature / optional behavior に関する失敗が出た場合は、用途に応じて以下へ置き換える。

- 認証必須: `get_current_active_user`
- 匿名許可: `get_optional_user`
- role 必須: `get_current_user_with_role(...)` または `require_admin`

### Non-goals

- mine-py の auth policy は変更しない。
- fast-domain endpoint path / schema / response contract は変更しない。
- mine-py 側に fast-domain auth wrapper を新設しない。
- 旧 `fast_domain.auth.routes` compatibility shim を fast-domain 側に戻すことは提案しない。

---

## Impact

### Impact on target package

mine-py で必須になる見込みの変更は、fast-domain submodule 更新と検証である。実装コードの import 変更は現時点では不要と判断する。

`src/domains/ani_video/api/review_routes.py` と `src/domains/ani_video/api/video_personal_tag_routes.py` は `fast_domain.auth.dependencies.current_user` を直接利用している。今回の fast-domain 変更後も動作する想定だが、auth docs 上は通常用途では `get_current_active_user` / `get_optional_user` の方が意図が明確なため、失敗時だけでなく将来の整理候補として扱う。

### Impact on fast-domain

fast-domain 側の追加実装は不要。今回の proposal は downstream 取り込み手順と検証範囲の共有を目的とする。

---

## Migration or rollout notes

mine-py 取り込み時は、まず submodule 更新だけで targeted tests を実行する。失敗が出なければ mine-py 側コード変更は不要。

失敗が出た場合の優先順位:

1. 旧 import path が残っていれば `fast_domain.auth.api.routes` へ変更する。
2. dependency override が効かない場合は、override key が `fast_domain.auth.dependencies.get_current_active_user` などの公開 callable になっているか確認する。
3. `current_user` 直接利用が原因なら、用途に応じて documented dependency に置き換える。

---

## Related files

- `fast-domain/src/fast_domain/auth/api/routes/__init__.py`
- `fast-domain/src/fast_domain/auth/backend.py`
- `fast-domain/src/fast_domain/invoke/io_capture.py`
- `mine-py/tests/domains/ani_dani/api/conftest.py`
- `mine-py/tests/domains/ani_niconico/api/conftest.py`
- `mine-py/tests/domains/ani_wiki/api/conftest.py`
- `mine-py/src/domains/ani_video/api/review_routes.py`
- `mine-py/src/domains/ani_video/api/video_personal_tag_routes.py`
- `mine-py/invoke.yaml`

---

## Discussion log

### 2026-05-06

- fast-domain #119-#121 の完了後に mine-py 影響を再確認した。
- mine-py 実コードでは `fast_domain.auth.api.routes.create_auth_router` と `fast_domain.auth.dependencies.*` の公開 API 利用に収まっており、追加の import path 修正は不要と判断した。
- `current_user` 直接利用は互換維持対象だが、失敗時または将来整理時の置換候補を proposal に明記した。

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
