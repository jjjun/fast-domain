---
id: 176
status: completed
priority: high
created: 2026-06-19
completed: 2026-06-19
stage: done
origin: mine-py#0@e21cb914
title: Use configured YouTube strategy in create-or-get helper
---

# Issue #176: Use configured YouTube strategy in create-or-get helper

## Problem

Adopted from incoming proposal
`docs/issues/incoming/adopted/mine_py__0__use_configured_youtube_api_key_in_get_or_create_youtube_asset.md`.

Consumer project workflows use
`AssetCreateService.get_or_create_youtube_asset()` to register or reuse generic
YouTube assets. In mine-py, `config.assets.youtube_api_key` is configured, but
this helper currently instantiates `YoutubeStrategy()` directly. That direct
strategy does not receive `youtube_api_key` or `youtube_metadata_fetcher`, so
metadata enrichment falls back to video-id-only metadata and new assets get
titles such as `YouTube Video: <video_id>` unless the caller supplies a title.

The generic admin endpoint path already uses `StrategyFactory.get_strategy("youtube")`,
which injects `config.assets.youtube_api_key` and
`config.assets.youtube_metadata_fetcher` into `YoutubeStrategy`.

## Proposed Solution

Make `AssetCreateService.get_or_create_youtube_asset()` use the configured
YouTube strategy path for metadata fetching.

Preferred implementation:

1. Replace the direct `YoutubeStrategy().fetch_metadata_async(...)` call with a
   configured strategy from `StrategyFactory.get_strategy("youtube")`.
2. Keep the static `YoutubeStrategy.extract_video_id()` and
   `YoutubeStrategy.is_valid_video_id()` uses for parsing and validation unless
   a smaller local refactor is needed.
3. Preserve no-key fallback behavior: valid video IDs should still create assets
   with fallback metadata when no API key is configured or the API request
   fails.

Implementation may use a private helper on `AssetCreateService` if that keeps
the configured strategy creation clear, but do not add mine-py-specific config
or caller parameters.

## Impact

- `src/fast_domain/assets/services/asset_create_service.py`
- `tests/integration_tests/assets/test_asset_create_or_get_service.py`
- Existing generic `POST /assets/youtubes` behavior should remain unchanged.
- Consumer projects should not need to pass a YouTube API key manually.

## Implementation Plan

1. Read the relevant docs before editing:
   - `docs/guides/README.md`
   - `docs/guides/assets/README.md`
   - `docs/guides/testing/README.md`
   - `docs/guides/testing/assets_testing.md`
2. Inspect `AssetCreateService.get_or_create_youtube_asset()`,
   `StrategyFactory`, and `YoutubeStrategy.fetch_metadata_async()`.
3. Change the helper so metadata fetching uses a configured YouTube strategy.
4. Preserve duplicate identity behavior and the existing early return for active
   existing assets. Existing asset reuse must not fetch metadata or overwrite
   title, source, visibility, note, or detail fields.
5. Keep fallback behavior for no-key or failed metadata fetch cases.

## Test Plan

Add focused regression coverage that fails on the current implementation and
passes after the fix:

- Configure a dummy `config.assets.youtube_api_key` and
  `config.assets.youtube_metadata_fetcher`, or monkeypatch/register a configured
  YouTube strategy through `StrategyFactory`.
- Call `AssetCreateService().get_or_create_youtube_asset(...)` with a sync
  session and no explicit title.
- Assert the created `AssetItemModel.title` is the fetched YouTube title, not
  `YouTube Video: <video_id>`.
- Assert `AssetItemYoutubeModel` stores channel, duration, thumbnail URL, and
  canonical YouTube URL from metadata.
- Assert no-key fallback still creates an asset with fallback title and detail
  metadata.
- Assert existing active asset reuse does not call metadata fetch and does not
  overwrite existing asset fields.

Run:

```bash
uv run pytest tests/integration_tests/assets/test_asset_create_or_get_service.py --no-cov
uv run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov
uv run issuekit check-encoding
issuekit validate
```

Runtime E2E is not required for this focused metadata configuration fix because
the change does not alter YouTube download behavior, thumbnail/download tasks,
yt-dlp, file delivery, purge, or video verification. If the implementation
touches those broader areas, also run the relevant assets runtime E2E checks
from `docs/guides/testing/assets_testing.md`.

## Acceptance Criteria

- `get_or_create_youtube_asset()` uses configured YouTube metadata enrichment.
- Generic `POST /assets/youtubes` behavior remains unchanged.
- Consumers such as mine-py do not need to pass the API key manually.
- Existing no-key fallback behavior remains available.
- Duplicate YouTube asset identity checks remain intact.
- Existing active asset reuse does not overwrite existing fields.

## Related Resources

- Origin: `mine-py#0@e21cb914`
- Adopted proposal:
  `docs/issues/incoming/adopted/mine_py__0__use_configured_youtube_api_key_in_get_or_create_youtube_asset.md`
- `src/fast_domain/assets/services/asset_create_service.py`
- `src/fast_domain/assets/strategies/__init__.py`
- `src/fast_domain/assets/strategies/youtube_strategy.py`

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-19

## Completion Notes

- Approved configured YouTube strategy fix for create-or-get helper.
- Verification: `Reviewed diff; UV_CACHE_DIR=/tmp/uv-cache uv run pytest tests/integration_tests/assets/test_asset_create_or_get_service.py --no-cov; UV_CACHE_DIR=/tmp/uv-cache uv run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov; UV_CACHE_DIR=/tmp/uv-cache uv run issuekit check-encoding; issuekit validate; git diff --check`
