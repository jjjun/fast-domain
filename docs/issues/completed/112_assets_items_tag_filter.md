# Issue: Assets items tag filter

## Status

- Created: 2026-05-02
- Completed: 2026-05-02
- Priority: Medium
- Source: mine-py proposal 015

## Problem

`GET /assets/items` can filter by `q`, `type`, and `source`, but it cannot filter
by attached tag names. Dashboard clients can only filter tags after receiving the
current page, so matching assets outside the page are missed.

## Expected Behavior

- `GET /assets/items?tags=sample` returns assets tagged exactly `sample`.
- `GET /assets/items?tags=bgm&tags=sample` uses OR semantics.
- Tag filtering combines with existing filters by AND.
- Tag filtering runs before ordering, offset, and limit.
- Blank tag query values are ignored after trimming.
- Existing list behavior is unchanged when `tags` is omitted or only blank.

## Implementation

- Added repeated `tags` support to `asset_filter_params()`.
- Added `AssetItemFilterParams.tags`.
- Added relationship-based tag filtering through `AssetItemModel.tags.any(...)`.
- Shared the filter builder between async and sync asset item repositories.
- Added repository and API integration coverage.
- Documented tag filtering in the assets guides.

## Verification

- `poetry run pytest tests/integration_tests/assets/test_asset_items_tag_filter.py --no-cov -q`
  - 6 passed
- `poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov`
  - 312 passed, 1 skipped
- `poetry run python -m compileall -q src/fast_domain/assets`
  - passed
- `poetry run e2e video --cases all`
  - passed

## Notes

YouTube download runtime E2E was not run because this change does not touch
YouTube download behavior.
