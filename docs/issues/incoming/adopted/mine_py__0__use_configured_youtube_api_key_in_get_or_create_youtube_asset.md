---
origin: mine-py#0@e21cb914
to: fast-domain
reply_to: 
created: 2026-06-19
title: Use configured YouTube API key in get_or_create_youtube_asset
---

# Proposal: Use configured YouTube API key in get_or_create_youtube_asset

Problem

mine-py config correctly provides `config.assets.youtube_api_key`, but some consumer-facing YouTube asset creation paths still create assets without fetching the real YouTube title.

The generic admin API path `POST /assets/youtubes` goes through `StrategyFactory.get_strategy("youtube")`. That factory injects `fast_domain.config.config.assets.youtube_api_key` into `YoutubeStrategy`, so metadata enrichment can call the YouTube Data API.

However, `fast_domain.assets.services.asset_create_service.AssetCreateService.get_or_create_youtube_asset()` currently calls `YoutubeStrategy().fetch_metadata_async(...)` directly. That direct strategy instance has no API key, so `YoutubeStrategy.fetch_metadata_async` falls back to video-id-only metadata. The resulting new asset title becomes `YouTube Video: <video_id>` unless the caller supplied a title.

Observed downstream impact

mine-py uses `get_or_create_youtube_asset()` from project domain workflows, including ani_video, video_studio, clip_anchor, and other sync-session create-or-link paths. In the current mine-py runtime, the YouTube API key is configured, but the direct helper path still does not use it. A local check showed:

```text
config_key_set=True
factory_strategy_key_set=True
direct_strategy_key_set=False
```

Suggested fix

Make `AssetCreateService.get_or_create_youtube_asset()` use the same configured YouTube metadata path as generic asset creation.

Acceptable implementation shapes:

1. Use `StrategyFactory.get_strategy("youtube")` and call `fetch_metadata_async(...)` on that configured strategy.
2. Or instantiate `YoutubeStrategy` with `api_key=fast_domain.config.config.assets.youtube_api_key` and `metadata_fetcher=config.assets.youtube_metadata_fetcher`.
3. If avoiding factory cache interaction is preferred, add a small private helper in `AssetCreateService` that builds a configured YouTube strategy in one place and reuse it from sync helper paths.

Keep the existing fallback behavior when no API key is configured or the API request fails: metadata extraction should still succeed for valid video IDs and fall back to `YouTube Video: <video_id>` when no title is available.

Implementation plan

1. Inspect `fast_domain.assets.services.asset_create_service.AssetCreateService.get_or_create_youtube_asset()`.
2. Replace the direct `YoutubeStrategy()` construction with the configured strategy path.
3. Preserve duplicate identity behavior and the existing early return for existing assets.
4. Add regression tests around configured metadata enrichment for the sync helper path.
5. Run focused assets tests and lint.

Test plan

Add fast-domain tests that fail on current code and pass after the fix:

- Configure `fast_domain.config.config.assets.youtube_metadata_fetcher` or monkeypatch the configured strategy to return metadata containing a title.
- Call `AssetCreateService().get_or_create_youtube_asset(...)` with a sync session and no explicit title.
- Assert the created `AssetItemModel.title` is the fetched YouTube title, not `YouTube Video: <video_id>`.
- Assert the created `AssetItemYoutubeModel` keeps channel, duration, thumbnail, and canonical URL metadata.
- Assert fallback still works when no key or fetcher is configured.
- Assert existing asset reuse does not overwrite the existing asset title, source, or metadata.

Acceptance criteria

- `get_or_create_youtube_asset()` uses configured YouTube metadata enrichment.
- Generic `POST /assets/youtubes` behavior remains unchanged.
- Consumers such as mine-py do not need to pass the API key manually.
- Existing no-key fallback behavior remains available.
- Duplicate YouTube asset identity checks remain intact.

Downstream mine-py impact

Expected mine-py code changes after this fast-domain fix: none for the core asset registration paths. mine-py already sets the key via `config.assets.youtube_api_key` from vault `[google].api_key` and allows `FAST_DOMAIN_YOUTUBE_API_KEY` to override it.

Recommended downstream verification after adopting the fixed fast-domain:

- Re-run a mine-py YouTube asset create path without explicit title, such as the ani_video YouTube asset route or video_studio create route.
- Confirm the new `asset_items.title` is the YouTube API title.
- No mine-py code change should be required unless a specific caller intentionally passes its own title override.
