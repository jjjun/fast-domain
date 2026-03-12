# Assets Handoff From mine-py

Updated: 2026-03-12

## Summary

`mine-py` prepared and executed the first migration step for the `assets` domain.
The generic assets core now exists in [`src/fast_domain/assets/`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/submod/fast-domain/src/fast_domain/assets).
`mine-py` keeps only project-specific workflows and relation semantics.

This document is the handoff note for follow-up work inside `fast-domain`.

## What Was Moved

- Generic asset models
  - `AssetItemModel`
  - subtype models for `audio`, `video`, `image`, `voice`, `youtube`, `link`
  - tag and tag-link models
- Generic repositories
- Generic schemas
- Generic services
  - create
  - read/update lifecycle
  - soft delete
  - purge
  - identity
  - tag service
- Generic strategies
- Generic `/assets` API
- Generic purge task
- `FastDomainConfig.assets` feature config

## What Stayed In mine-py

- `ani_video_asset_link` and its repository/service/query logic
- role semantics such as `thumbnail`, `pv`, `official_site`
- thumbnail / preview projection for `ani_video`
- `VoiceAssetService`
- voice generation workflow
- project-side relation cleanup implementations

## Current Integration Shape

### fast-domain

- `fast_domain.assets` is the generic implementation root.
- `FastDomainConfig.assets` now owns:
  - `enable`
  - `router_path`
  - `model_location`
  - `task_packages`
  - `purge_retention_days`
  - `youtube_api_key`
  - `youtube_metadata_fetcher`
  - `soft_delete_relation_cleanup`
  - `purge_relation_cleanup`

### mine-py

- [`src/domains/assets/`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/domains/assets) is now a compatibility wrapper for the generic core.
- `mine-py` config injects project hooks in [`src/mine_py/config_hook.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/mine_py/config_hook.py):
  - soft delete relation cleanup for `ani_video_asset_link`
  - purge relation cleanup for `ani_video_asset_link`
  - YouTube API key

## Important Design Decisions

1. `delete` is always soft delete.
2. `purge` is hard delete plus file deletion.
3. purge remains asset-centric in the core.
4. project-specific relation hard delete is injected through hooks.
5. identity is canonical:
   - file assets: `content_hash`
   - youtube: `video_id`
   - link: `normalized_url`
6. re-creating an asset with the same identity as a soft-deleted asset is still rejected.

## Files To Review First

### fast-domain

- [`src/fast_domain/assets/config.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/submod/fast-domain/src/fast_domain/assets/config.py)
- [`src/fast_domain/assets/api/asset_routes.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/submod/fast-domain/src/fast_domain/assets/api/asset_routes.py)
- [`src/fast_domain/assets/services/asset_purge_service.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/submod/fast-domain/src/fast_domain/assets/services/asset_purge_service.py)
- [`src/fast_domain/assets/tasks/assets.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/submod/fast-domain/src/fast_domain/assets/tasks/assets.py)
- [`src/fast_domain/assets/strategies/__init__.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/submod/fast-domain/src/fast_domain/assets/strategies/__init__.py)
- [`src/fast_domain/assets/strategies/youtube_strategy.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/submod/fast-domain/src/fast_domain/assets/strategies/youtube_strategy.py)
- [`src/fast_domain/config.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/submod/fast-domain/src/fast_domain/config.py)
- [`src/fast_domain/config_hook.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/submod/fast-domain/src/fast_domain/config_hook.py)
- [`src/fast_domain/invoke/loader.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/submod/fast-domain/src/fast_domain/invoke/loader.py)
- [`src/fast_domain/exceptions.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/submod/fast-domain/src/fast_domain/exceptions.py)

### mine-py

- [`src/mine_py/config_hook.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/mine_py/config_hook.py)
- [`src/domains/assets/`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/domains/assets)
- [`src/domains/assets/services/voice_asset_service.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/domains/assets/services/voice_asset_service.py)
- [`src/domains/ani_video/services/ani_video_asset_link_cleanup_service.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/domains/ani_video/services/ani_video_asset_link_cleanup_service.py)
- [`src/domains/ani_video/services/ani_video_asset_link_purge_service.py`](/C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/domains/ani_video/services/ani_video_asset_link_purge_service.py)

## Verified Tests

The following tests were run after the migration step:

- `tests/domains/assets/test_youtube_api_title.py`
- `tests/domains/assets/test_link_create_schema.py`
- `tests/domains/assets/test_asset_purge_service.py`
- `tests/domains/anime/test_ani_video_assets_soft_delete.py`
- `tests/domains/assets/test_asset_crud_endpoints.py`
- `tests/domains/assets/test_asset_link.py`
- `tests/domains/assets/test_link_strategy_metadata.py`
- `tests/domains/anime/test_ani_video_assets_endpoint.py`
- `tests/domains/anime/test_ani_video_thumbnail.py`

Result:

- `59 passed`
- `2 skipped`

## Follow-up Work For fast-domain

- Split `link_strategy` and `youtube_strategy` into validator / identity builder / adapter layers.
- Decide whether `youtube_metadata_fetcher` should remain a config callback or become a dedicated adapter interface.
- Add first-party fast-domain docs for the assets feature under `docs/guides/`.
- Add fast-domain-native tests for `fast_domain.assets` instead of relying on mine-py compatibility coverage.
- Decide whether wrapper compatibility in `mine-py/src/domains/assets` should remain temporarily or be deleted after downstream callers are updated.
