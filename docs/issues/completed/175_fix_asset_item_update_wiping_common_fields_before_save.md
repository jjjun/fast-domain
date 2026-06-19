---
id: 175
status: completed
priority: high
created: 2026-06-19
completed: 2026-06-19
stage: done
origin: mine-py#0@af036744
title: Fix asset item update wiping common fields before save
---

# Issue #175: Fix asset item update wiping common fields before save

## Problem

Adopted from an incoming cross-project proposal.

## Proposed Solution

# Proposal: Fix asset item update wiping common fields before save

Problem

mine-py received mine-js-monorepo#608@8be56034 reporting that generic asset item edits appear to succeed but do not persist. Initial suspicion was visibility only, but direct runtime reproduction shows title, note, and visibility all fail to persist through PATCH /assets/items/{item_id}.

Reproduction

Using mine-py's real app route discovery with fast_domain.assets.api enabled, a temporary SQLite DB, and an authenticated admin user:

1. POST /assets/links with title=Before, note=before, visibility=authenticated.
2. PATCH /assets/items/{id} with title=After, note=after, visibility=public.
3. PATCH returns 200 but response still contains title=Before, note=before, visibility=authenticated.
4. Fresh GET /assets/items/{id} and direct DB read also show the original values.
5. updated_at changes, proving an UPDATE occurs, but the common editable fields are restored before save.

Observed root cause

fast_domain.assets.services.asset_item_service.AssetItemService.update_asset() currently mutates the loaded AssetItemModel first, then calls AssetIdentityService.ensure_unique_identity(). That uniqueness check calls AssetItemRepository.get_by_identity(), which uses AssetItemRepository.find(). The repository find query uses execution_options(populate_existing=True). The AsyncSession is configured with autoflush=False.

Because the pending title/note/visibility changes are not flushed before the uniqueness query, the populate_existing query refreshes the same asset instance from the database and overwrites the just-assigned in-memory values. The later save/commit persists only incidental updated_at changes.

Suggested fix

Move the identity calculation and uniqueness check before applying common editable field mutations, or otherwise prevent the uniqueness check from refreshing the target asset after mutation. Since generic common updates do not modify type-specific identity fields, checking the current identity before title/note/visibility assignment should preserve behavior while avoiding the refresh wipe.

Potential shape:

- Load asset with detail options.
- Build identity from the loaded asset.
- ensure_unique_identity(..., exclude_asset_id=asset.id).
- Apply title, note, visibility mutations.
- Assign identity_type/key if still needed.
- save, commit, and fresh read response.

Test plan

Add fast-domain tests that fail on current code and pass after the fix:

- Service-level regression: update AssetItemUpdate(title, note, visibility) for a link asset where the repository uniqueness check reads the same row; assert the returned asset and stored row keep new title/note/visibility.
- API-level persistence regression: create a link or youtube asset, PATCH /assets/items/{id}, then GET /assets/items/{id} and assert title/note/visibility persist.
- Cover PUT as well if it does not share route logic; current route shares logic, so one API test can use PATCH and a lightweight PUT test can assert the same handler behavior.

Acceptance criteria

- PATCH /assets/items/{id} persists title, note, and visibility.
- PUT /assets/items/{id} has the same persistence behavior.
- Response is generated from the persisted updated record.
- Existing duplicate identity protection remains intact.

Origin context

This was discovered while investigating mine-py incoming proposal mine-js-monorepo#608@8be56034.

## Impact

- Adopted proposal content should be reviewed locally.

## Implementation Plan

1. Triage the adopted proposal into local implementation steps.

## Test Plan

- Run the relevant local verification commands.

## Related Resources

- Origin: `mine-py#0@af036744`

## Handoff

- Summary: Moved asset identity uniqueness check before common field mutation and added PATCH/PUT persistence regressions.
- Branch: `main`
- Commit: `372e0fb`

**Completed**: 2026-06-19

## Completion Notes

- Verified asset item common field update fix and PATCH/PUT persistence regressions.
- Verification: `uv run pytest tests/unit_tests/assets/test_asset_item_service.py tests/integration_tests/assets/test_asset_link_endpoint.py --no-cov; uv run issuekit check-encoding; issuekit validate`
