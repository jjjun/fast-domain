# Proposal #026: mine-py adopt fast-domain public helpers

## Metadata

| Item | Value |
|------|---|
| ID | 026 |
| Target package | `mine-py` |
| Type | `migration / contract` |
| Status | `proposed` |
| Created | 2026-05-18 |
| Updated | 2026-05-18 |

---

## Summary

fast-domain に、mine-py から提案された helper extraction のうち受け入れ対象だった 3 件を実装した。

mine-py 側では、domain ごとに重複している asset observability helper、task CLI parameter parser、multipart asset upload の `meta` parser を fast-domain の public helper import に置き換えられる。

この proposal は fast-domain 側の実装完了を mine-py 側へ伝え、mine-py 側で行う移行作業、非対象範囲、検証範囲を整理する。

---

## Background

mine-py 側で以下の提案が作成された。

- `mine-py/docs/proposals/046_fast_domain_asset_observability_helpers.md`
- `mine-py/docs/proposals/047_fast_domain_task_cli_helpers.md`
- `mine-py/docs/proposals/048_fast_domain_asset_meta_field_parser.md`

fast-domain 側でレビューした結果、3 件とも consumer project の重複削減と contract drift 防止に有効と判断した。ただし asset observability については fast-domain の責務境界に合わせ、project-specific role / relation traversal / child synchronization は mine-py 側に残す前提で pure helper として実装した。

fast-domain 側の対応 issue:

- `docs/issues/completed/146_asset_observability_helpers_for_consumer_links.md`
- `docs/issues/completed/147_task_cli_param_helpers.md`
- `docs/issues/completed/148_public_asset_meta_field_parser.md`

---

## Current state and problem

### Current state

mine-py では次の処理が domain ごとに重複している。

- `ani_dani` / `ani_niconico` の asset observability
  - observed URL の trim / 空値除外 / 重複除去
  - HTTP URL 判定
  - live asset link からの `source_url` 抽出
  - thumbnail status の `empty` / `ready` / `missing` 判定
- `ani_dani` / `ani_niconico` task shared module の CLI parameter parsing
  - comma-separated string parser
  - comma-separated int parser
  - mode normalization
- `ani_video` asset route helper の multipart `meta` parser

fast-domain 側では、これらを再利用できる public helper として追加済み。

### Problem

mine-py 側が独自 helper を持ち続けると、fast-domain の generic asset / invoke contract と挙動が drift する。特に multipart `meta` parser は HTTP error detail も含めて fast-domain の generic assets API と揃える価値がある。

asset observability については、fast-domain が project 固有 relation semantics を持たない方針のため、mine-py 側に wrapper を残しつつ、共通判定だけを fast-domain helper に寄せる必要がある。

---

## Proposed change

### Proposal

mine-py 側で fast-domain の新しい public helper を採用する。

#### 1. Asset observability helper

Use:

```python
from fast_domain.assets.observability import (
    THUMBNAIL_STATUS_EMPTY,
    THUMBNAIL_STATUS_MISSING,
    THUMBNAIL_STATUS_READY,
    determine_thumbnail_status,
    is_valid_http_url,
    live_asset_source_urls,
    normalize_observed_urls,
    refresh_thumbnail_observability,
)
```

Target files:

- `src/domains/ani_dani/services/ani_dani_asset_observability.py`
- `src/domains/ani_niconico/services/ani_niconico_asset_observability.py`
- optionally `src/domains/ani_yt/services/ani_yt_asset_observability.py` for shared status constants / URL validation only

Keep in mine-py:

- domain-specific URL extraction such as `get_detail_thumbnail_urls()`
- role / enum mapping such as `iter_detail_roles_and_urls()`
- project-specific child relation traversal
- YouTube-specific `thumbnail_sync_status` logic

#### 2. Task CLI parameter helper

Use:

```python
from fast_domain.tasks.cli_helpers import (
    normalize_mode,
    parse_csv_ints,
    parse_csv_values,
)
```

Target files:

- `src/domains/ani_dani/tasks/_shared.py`
- `src/domains/ani_niconico/tasks/_shared.py`

Keep in mine-py:

- `sync_item_assets_by_work_id()`
- `sync_item_assets_by_nanime_id()`
- progress snapshot / repository / session helpers

#### 3. Multipart asset upload `meta` parser

Use:

```python
from fast_domain.assets.upload_helpers import parse_meta_field
```

Target files:

- `src/domains/ani_video/api/_asset_route_helpers.py`
- `src/domains/ani_video/api/video_asset_routes.py`
- `src/domains/ani_video/api/studio_routes.py`

Remove mine-py's duplicated `parse_meta_field()` implementation. Keep `asset_with_link_response()` and project-specific exception handling in mine-py unless those are handled by a separate cleanup.

### Non-goals

- Do not move mine-py domain roles, enum definitions, or relation traversal into fast-domain.
- Do not change mine-py API response shape.
- Do not change asset ingestion service behavior in this migration.
- Do not migrate `raise_asset_http_error()` as part of this proposal.

---

## Impact

### Impact on target package

mine-py can remove duplicated helper implementations and depend on fast-domain public contracts.

Expected behavior should remain the same for:

- asset observability persisted fields
- CLI parsing of comma-separated values and mode options
- multipart upload `meta` validation error contract

The main code change is import replacement plus thin wrapper adjustment where domain-specific behavior remains.

### Impact on fast-domain

No additional fast-domain implementation is required for this proposal. The relevant helpers have already been added:

- `src/fast_domain/assets/observability.py`
- `src/fast_domain/tasks/cli_helpers.py`
- `src/fast_domain/assets/upload_helpers.py`

fast-domain docs were updated:

- `docs/guides/assets/README.md`
- `docs/guides/assets/upload_field_resolution.md`
- `docs/guides/invoke/cli_helpers.md`

---

## Migration or rollout notes

1. Update mine-py's fast-domain dependency to a revision that includes completed issues #146-#148.
2. Replace duplicated imports in `ani_video` first because `parse_meta_field()` is a direct behavior-preserving extraction.
3. Replace task CLI helpers in `ani_dani` / `ani_niconico`.
4. Replace asset observability common pieces while keeping mine-py wrapper functions for domain-specific traversal and role mapping.
5. Run focused mine-py tests for the touched modules.
6. Run runtime asset checks if the migration touches persisted asset observability update flows or upload endpoints.

Suggested verification on mine-py:

```bash
uv run pytest tests -k "asset_observability or task or asset_route or ani_video" --no-cov
```

If mine-py has runtime E2E commands for video upload or asset sync flows, include the relevant subset after the import migration.

---

## Related files

fast-domain:

- `src/fast_domain/assets/observability.py`
- `src/fast_domain/tasks/cli_helpers.py`
- `src/fast_domain/assets/upload_helpers.py`
- `src/fast_domain/assets/api/routes.py`
- `tests/unit_tests/assets/test_observability.py`
- `tests/unit_tests/assets/test_upload_helpers.py`
- `tests/unit_tests/tasks/test_cli_helpers.py`
- `docs/issues/completed/146_asset_observability_helpers_for_consumer_links.md`
- `docs/issues/completed/147_task_cli_param_helpers.md`
- `docs/issues/completed/148_public_asset_meta_field_parser.md`

mine-py:

- `src/domains/ani_dani/services/ani_dani_asset_observability.py`
- `src/domains/ani_niconico/services/ani_niconico_asset_observability.py`
- `src/domains/ani_yt/services/ani_yt_asset_observability.py`
- `src/domains/ani_dani/tasks/_shared.py`
- `src/domains/ani_niconico/tasks/_shared.py`
- `src/domains/ani_video/api/_asset_route_helpers.py`
- `src/domains/ani_video/api/video_asset_routes.py`
- `src/domains/ani_video/api/studio_routes.py`

---

## Discussion log

### 2026-05-18

- mine-py proposals #046-#048 were reviewed in fast-domain.
- fast-domain accepted all three ideas with scoped responsibility boundaries.
- fast-domain implemented public helpers and completed issues #146-#148.
- Verification completed:
  - `uv run ruff check ...`
  - `uv run pytest tests/unit_tests/assets/test_upload_helpers.py tests/unit_tests/assets/test_observability.py tests/unit_tests/tasks/test_cli_helpers.py --no-cov`
  - `uv run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov`
  - `uv run pytest tests/unit_tests/tasks tests/unit_tests/invoke --no-cov`
  - `uv run e2e video --cases all`

---

## Decision

- Decision: Proposed for mine-py migration
- Date: 2026-05-18
- Related fast-domain issues:
  - `docs/issues/completed/146_asset_observability_helpers_for_consumer_links.md`
  - `docs/issues/completed/147_task_cli_param_helpers.md`
  - `docs/issues/completed/148_public_asset_meta_field_parser.md`
