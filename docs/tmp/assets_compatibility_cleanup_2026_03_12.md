# Assets Compatibility Cleanup Memo

Updated: 2026-03-12

## Purpose

This memo lists assets-related compatibility code that still exists in `fast-domain`, whether it is worth removing now, and what a consumer project may need to change if removal happens.

The assumption for this memo is:

- `fast-domain` is not yet broadly distributed
- only one known consumer project needs to be updated
- breaking internal compatibility is acceptable if it improves the assets core now

## Current Compatibility Candidates

### 1. `AssetItemModel.to_dict()`

Location:

- `src/fast_domain/assets/models/asset_item.py`

Current state:

- `to_dict()` no longer owns the response contract
- it is now only a compatibility wrapper over `fast_domain.assets.serializers.serialize_asset_item()`

Why it exists:

- to avoid breaking any code that still calls `asset.to_dict()` directly

Recommendation:

- remove it if the consumer project does not call `AssetItemModel.to_dict()` directly

Why removal is reasonable:

- assets responses are already standardized around serializers
- keeping both `to_dict()` and serializers encourages dual entry points
- future refactors are safer if the serializer is the only response contract

Consumer project changes if removed:

- replace direct `asset.to_dict()` calls with `serialize_asset_item(asset)` or API response usage
- update any tests that assert against `to_dict()`

Confirmed consumer impact found in `mine-py`:

- `src/domains/ani_video/api/video_asset_routes.py`
  - `asset.to_dict()` is used in the add-asset response
- `src/domains/ani_video/services/ani_video_asset_query_service.py`
  - `asset.to_dict()` is used when building `assets_with_links`
- `src/domains/voicescript/models/voice_script_line_log.py`
  - `self.asset_item.to_dict()` is used inside `VoiceScriptLineLogModel.to_dict()`

Recommended replacement in those files:

- import `serialize_asset_item` from `fast_domain.assets.serializers`
- replace `asset.to_dict()` with `serialize_asset_item(asset)`
- replace `self.asset_item.to_dict()` with `serialize_asset_item(self.asset_item)`

Suggested search:

```bash
rg "AssetItemModel\\.to_dict|\\.to_dict\\(" .
```

### 2. Sync metadata methods on `LinkStrategy` / `YoutubeStrategy`

Locations:

- `src/fast_domain/assets/strategies/link_strategy.py`
- `src/fast_domain/assets/strategies/youtube_strategy.py`
- `src/fast_domain/assets/strategies/base.py`

Current state:

- create flows use `fetch_metadata_async()`
- sync `fetch_metadata()` still exists
- base strategy also defines async fallback as `return self.fetch_metadata(...)`

Why it exists:

- compatibility for older direct strategy usage and older tests that patched sync methods

Recommendation:

- do not remove immediately unless you confirm the consumer project never calls these strategies directly in sync code

Why caution is needed:

- some unit tests still intentionally call sync metadata helpers
- a consumer project may still monkeypatch `fetch_metadata()` directly

Practical recommendation:

- keep both for now
- document `fetch_metadata_async()` as the create-path contract
- if you later remove sync helpers, do it in a focused breaking-change pass

Consumer project changes if removed later:

- update tests to patch `fetch_metadata_async()`
- stop calling sync metadata helpers directly

Suggested search:

```bash
rg "fetch_metadata\\(|fetch_metadata_async\\(" .
```

### 3. `AssetDeleteService` sync variant

Location:

- `src/fast_domain/assets/services/asset_delete_service.py`

Current state:

- assets HTTP flow uses `AsyncAssetDeleteService`
- sync `AssetDeleteService` also exists and is re-exported from `fast_domain.assets.services`

Why it exists:

- likely symmetry / compatibility with older sync caller patterns

Recommendation:

- check usage first; if there is no sync caller, this is a good removal candidate

Why removal is reasonable:

- current assets API and most modern flows are async
- unused public surface increases maintenance cost

Consumer project changes if removed:

- replace direct sync delete service usage with:
  - `AsyncAssetDeleteService`, or
  - project-side sync workflow calling the model / repository layer explicitly

Confirmed consumer impact found in `mine-py`:

- `src/domains/ani_video/api/video_asset_routes.py`
  - imports and uses `AssetDeleteService`

Recommended replacement in that file:

- either switch to an async route and use `AsyncAssetDeleteService`
- or keep a project-local sync delete flow instead of importing `AssetDeleteService` from `fast-domain`

Applied local consumer-side cleanup:

- `mine-py/src/domains/ani_video/api/video_asset_routes.py`
  - replaced `AssetDeleteService` import with a project-local sync soft-delete helper

Suggested search:

```bash
rg "AssetDeleteService|AsyncAssetDeleteService" .
```

## Candidates That Are Not Good Cleanup Targets Right Now

### `@create_endpoint` for tag create

Location:

- `src/fast_domain/assets/api/asset_routes.py`

Current state:

- assets tag creation still uses the framework decorator

Recommendation:

- do not treat this as compatibility debt

Why:

- this is a framework pattern, not a legacy shim
- removing it only in assets would reduce consistency with the rest of `fast-domain`

### `StrategyFactory.register_strategy()`

Location:

- `src/fast_domain/assets/strategies/__init__.py`

Current state:

- explicit strategy overrides are still part of the extension surface

Recommendation:

- keep it

Why:

- this is a legitimate extension point, not compatibility-only code

## Removal Priority

Recommended order:

1. `AssetItemModel.to_dict()`
2. `AssetDeleteService` if unused
3. sync metadata helpers only after consumer/test confirmation

## Consumer Project Checklist

If you decide to remove compatibility code, check the consumer project for:

### A. Direct serialization usage

Search for:

- `asset.to_dict()`
- `AssetItemModel.to_dict`

Change to:

- `serialize_asset_item(asset)`, or
- rely on HTTP API responses

### B. Direct delete service usage

Search for:

- `AssetDeleteService`
- `AsyncAssetDeleteService`

Change to:

- `AsyncAssetDeleteService` for async paths
- or an explicit project-side delete flow if sync behavior is still required

### C. Direct strategy metadata patching

Search for:

- `fetch_metadata(`
- `fetch_metadata_async(`
- `LinkStrategy`
- `YoutubeStrategy`

Change to:

- patch `fetch_metadata_async()` for create-path tests
- stop relying on sync metadata helpers in new code

## My Recommendation

If you want to spend compatibility budget now, the safest and highest-value cleanup is:

1. remove `AssetItemModel.to_dict()`
2. inspect and potentially remove `AssetDeleteService`
3. keep sync metadata helpers for now

That gives a cleaner assets core without creating unnecessary migration work.
