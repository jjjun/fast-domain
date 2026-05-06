# Proposal #012: mine-py の auth router import path 更新

## Metadata

| Item | Value |
|------|---|
| ID | 012 |
| Target package | `mine-py` |
| Type | `migration` |
| Status | `proposed` |
| Created | 2026-05-06 |
| Updated | 2026-05-06 |

---

## Summary

fast-domain の auth refactoring により、auth router の公開経路は
`fast_domain.auth.api.routes.create_auth_router` / `fast_domain.auth.api.ROUTERS` を基準に整理された。
mine-py の実コードは現行の `fast_domain.auth.dependencies` を利用しており、この変更による修正は不要だった。

一方、mine-py の一部 test fixture には旧 import path の
`fast_domain.auth.routes.create_auth_router` が残っている。この module は現行 fast-domain には存在しないため、
mine-py が更新後 fast-domain を取り込むと該当 fixture の import で失敗する。

---

## Background

fast-domain の `docs/issues/active/118_auth_refactoring_jwt_ops_followup.md` で、
auth のデッドコード除去、config / normalization 集約、JWT strategy cache、cookie helper、auth router の遅延 factory 化を実施した。

この変更に伴い、fast-domain を利用している mine-py 側に破壊的影響がないか確認した。
確認時点で mine-py 側には `src/mine_py/config_hook.py` と
`tests/unit_tests/test_auth_jwt_config_hook.py` に別作業の未コミット変更があるため、本 proposal は
mine-py の実ファイルを直接修正せず、必要な変更点を提案として整理する。

---

## Current state and problem

### Current state

mine-py の実コードでは、主に以下の fast-domain auth API を使っている。

- `fast_domain.auth.dependencies.require_admin`
- `fast_domain.auth.dependencies.get_current_user_with_role`
- `fast_domain.auth.dependencies.get_current_active_user`
- `fast_domain.auth.dependencies.get_optional_user`
- `fast_domain.auth.models.User`

これらは今回の fast-domain refactoring 後も維持されている。

一方で、以下の test fixture は旧 path を import している。

- `tests/domains/ani_dani/api/conftest.py`
- `tests/domains/ani_niconico/api/conftest.py`
- `tests/domains/ani_wiki/api/conftest.py`

```python
from fast_domain.auth.routes import create_auth_router
```

### Problem

更新後 fast-domain では `fast_domain.auth.routes` module は存在しない。
実際に更新後 fast-domain の `src` を mine-py の import 解決で優先した確認では、以下の結果になった。

```text
OK fast_domain.auth.api.routes
FAIL fast_domain.auth.routes: ModuleNotFoundError
```

そのため、mine-py 側で該当 fixture を使う test は import error で失敗する。

---

## Proposed change

### Proposal

mine-py の 3 fixture で import path を現行 fast-domain の公開経路へ変更する。

```python
from fast_domain.auth.api.routes import create_auth_router
```

対象:

- `tests/domains/ani_dani/api/conftest.py`
- `tests/domains/ani_niconico/api/conftest.py`
- `tests/domains/ani_wiki/api/conftest.py`

### Non-goals

- mine-py の auth policy は変更しない
- endpoint path / schema / response contract は変更しない
- `require_admin` / `get_current_user_with_role` の利用方針は変更しない
- fast-domain 側に `fast_domain.auth.routes` compatibility shim を戻すことは提案しない

---

## Impact

### Impact on target package

mine-py 側の必要変更は test fixture の import path 更新のみ。
実コード上、今回削除された `require_auth`、`get_current_verified_user`、`UserRole.GUEST` への依存は見つかっていない。

`guest` 文字列は review API の test name / email prefix / 表示文言としてのみ使われており、
fast-domain の `UserRole.GUEST` 削除とは無関係。

### Impact on fast-domain

fast-domain 側で追加変更は不要。

`create_auth_router` の公開経路は `fast_domain.auth.api.routes` と `fast_domain.auth.api` の `ROUTERS` factory を基準にする。
旧 `fast_domain.auth.routes` module は guide 上の推奨経路ではなく、compatibility shim も現時点では不要。

---

## Migration or rollout notes

1. mine-py の submodule `submod/fast-domain` を今回の fast-domain refactoring 取り込み版へ更新する。
2. 上記 3 fixture の import path を変更する。
3. 対象 test を実行する。

推奨検証:

```bash
poetry run pytest tests/domains/ani_dani/api tests/domains/ani_niconico/api tests/domains/ani_wiki/api -q
```

必要に応じて auth 周辺の smoke test も実行する。

```bash
poetry run pytest tests/domains/ani_source/test_streaming_service_auth_routes.py tests/domains/trend/test_trend_auth_routes.py tests/domains/infra/test_infra_auth_routes.py tests/domains/finance/test_fin_auth_routes.py -q
```

---

## Related files

- `fast-domain/docs/issues/active/118_auth_refactoring_jwt_ops_followup.md`
- `fast-domain/docs/issues/active/120_auth_api_routes_endpoint_split.md`
- `fast-domain/docs/issues/active/121_auth_dynamic_dependency_removal.md`
- `mine-py/tests/domains/ani_dani/api/conftest.py`
- `mine-py/tests/domains/ani_niconico/api/conftest.py`
- `mine-py/tests/domains/ani_wiki/api/conftest.py`

---

## Discussion log

### 2026-05-06

- fast-domain refactoring 後の mine-py 影響を grep と import 確認で調査。
- 実コード側の auth dependency 利用は現行公開 API 内に収まっていることを確認。
- 旧 `fast_domain.auth.routes` import が test fixture 3 箇所に残っているため、mine-py 側 migration proposal として切り出した。

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
