# Assets Refactor Consumer Investigation

Updated: 2026-03-12

## Purpose

This memo is for projects that use `fast_domain.assets`.

The recent refactor in `fast-domain` was mainly internal, but consumer projects should still review a few integration points to confirm they are not relying on old implementation details.

## Summary

The following areas were refactored in `fast-domain`:

- async-safe metadata fetching for `link` and `youtube`
- removal of config-bound default strategy singleton behavior
- safer rollback boundary in asset update flow
- cleanup of `fast_domain.assets.services` public imports
- removal of an unused duplicate hard-delete helper in the repository layer

The `/assets` HTTP API contract was not intentionally changed.

For normal consumers that only call the generic assets API, no code change is expected.

## What Changed In fast-domain

### 1. Link / YouTube metadata fetch now has async-safe create flow

Current create flow for `link` and `youtube` uses async metadata fetching internally.

Implication:

- projects that only use `/assets/links` or `/assets/youtubes` do not need changes
- projects that monkeypatch strategy methods in tests may need to patch async methods too

Relevant methods:

- `LinkStrategy.fetch_metadata_async()`
- `YoutubeStrategy.fetch_metadata_async()`

### 2. Default strategies are no longer cached globally

`StrategyFactory.get_strategy()` no longer stores default strategies in a process-global cache.

Implication:

- projects that only use standard feature config do not need changes
- projects that assumed a stateful default strategy instance would persist across calls should review that assumption
- explicit `StrategyFactory.register_strategy()` overrides still matter

### 3. Asset update flow now keeps validation and rollback handling tighter

`AssetItemService.update_asset()` was adjusted so exceptions during validation / uniqueness checks are handled inside the transaction block.

Implication:

- no expected consumer code change
- this should reduce session contamination in app code and tests

### 4. `fast_domain.assets.services` package exports were fixed

The package now imports the services it lists in `__all__`.

Implication:

- existing explicit module imports still work
- package-level imports are now safer

### 5. Unused repository-level hard-delete helper was removed

`SyncAssetItemRepository.permanent_delete_with_file()` was removed because purge behavior should live in `AssetPurgeService`.

Implication:

- if a consumer project directly called this helper, it must be migrated
- normal API users are unaffected

## Consumer Projects: What To Check

Please investigate the following points in any project using `fast_domain.assets`.

### A. Direct strategy usage

Search for:

- `StrategyFactory`
- `LinkStrategy`
- `YoutubeStrategy`
- `register_strategy`

Questions:

- Does the project instantiate or override strategies directly?
- Does it assume a default strategy instance is cached and reused?
- Does it monkeypatch `fetch_metadata()` without handling `fetch_metadata_async()`?

### B. Direct repository usage

Search for:

- `SyncAssetItemRepository`
- `permanent_delete_with_file`

Questions:

- Is the removed helper used anywhere?
- If yes, can it be replaced with `AssetPurgeService`?

### C. Service package imports

Search for:

- `from fast_domain.assets.services import`

Questions:

- Are there any workarounds or local wrappers that were added because package-level imports were previously broken?
- Can those be simplified now?

### D. YouTube metadata override tests

Search for:

- `youtube_metadata_fetcher`
- `fetch_metadata`
- `fetch_metadata_async`

Questions:

- Does the project override YouTube metadata through config hook only?
- Does it patch strategy methods directly in tests?
- If tests patch only sync metadata methods, do they need async patching now?

## Expected Consumer Impact

### No change expected

If the project:

- only calls the `/assets` HTTP API
- only uses `config.assets.youtube_api_key`
- only uses config hook cleanup callbacks
- does not directly call strategy or repository internals

then no change is likely required.

### Change may be required

If the project:

- directly calls `SyncAssetItemRepository.permanent_delete_with_file()`
- directly patches `LinkStrategy.fetch_metadata()` or `YoutubeStrategy.fetch_metadata()` in async create-path tests
- relies on process-global strategy instance reuse

then review and code changes may be required.

## Recommended Investigation Commands

Example ripgrep targets:

```bash
rg "StrategyFactory|LinkStrategy|YoutubeStrategy|register_strategy" .
rg "SyncAssetItemRepository|permanent_delete_with_file" .
rg "from fast_domain.assets.services import" .
rg "youtube_metadata_fetcher|fetch_metadata_async|fetch_metadata" .
```

## Recommended Response Back To fast-domain Maintainers

If any usage is found, please report:

1. file path
2. exact symbol being used
3. whether it is production code or test code
4. whether the project depends on old behavior or just references the symbol incidentally

## Current Conclusion

At this point, the refactor appears low-risk for ordinary consumers of the generic assets API.

The main risk is not runtime API breakage, but hidden coupling to internals in:

- direct strategy tests
- direct repository calls
- assumptions about singleton-like strategy reuse
