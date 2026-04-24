# Assets Configuration

This page describes how the assets feature is turned on and how consumer projects extend it.

## Config Object

`FastDomainConfig.assets` uses `AssetConfig` from `src/fast_domain/assets/config.py`.

Current fields:

- `enable`
- `router_path`
- `model_location`
- `task_packages`
- `purge_retention_days`
- `verification_stale_after_hours`
- `verification_ffprobe_binary`
- `youtube_api_key`
- `youtube_metadata_fetcher`
- `audio_metadata_verifier`
- `video_metadata_verifier`
- `soft_delete_relation_cleanup`
- `purge_relation_cleanup`

## Default Values

```python
AssetConfig(
    enable=False,
    router_path="fast_domain.assets",
    model_location="fast_domain.assets",
    task_packages="fast_domain.assets.tasks",
    purge_retention_days=3,
    verification_stale_after_hours=24 * 30,
    verification_ffprobe_binary="ffprobe",
    youtube_api_key=None,
    youtube_metadata_fetcher=None,
    audio_metadata_verifier=None,
    video_metadata_verifier=None,
    soft_delete_relation_cleanup=None,
    purge_relation_cleanup=None,
)
```

## What Each Field Means

`enable`
: Enables the feature. When true, `FastDomainConfig.get_router_paths()` resolves and appends `config.assets.router_path`, and `FastDomainConfig.get_model_locations()` resolves and appends `config.assets.model_location`.

`router_path`
: Package path scanned for routers. The default package exposes the `/assets` router.

`model_location`
: Package path scanned for SQLAlchemy models.

`task_packages`
: Task package list for invoke discovery. Use `get_task_packages()` when the value may be a string or list.

`purge_retention_days`
: Soft-deleted assets become purge candidates after this many days.

`verification_stale_after_hours`
: Age threshold used by `verify_assets(mode="stale")` when operators want periodic rechecks.

`verification_ffprobe_binary`
: Binary name or absolute path used by the built-in audio/video verifier when project callbacks are not supplied.

`youtube_api_key`
: Optional YouTube Data API key. When omitted, YouTube assets still work, but metadata falls back to minimal values derived from the URL and video ID.

`youtube_metadata_fetcher`
: Optional callback override for YouTube metadata lookup. The current strategy passes `video_id` into this callback and expects a dict containing fields such as `title`, `channel_name` or `channel_title`, `duration_ms` or `duration_seconds`, and `thumbnail_url`.

`audio_metadata_verifier`
: Optional callback override for audio verification. The callback receives the resolved stored file path and should return a dict such as `{"duration_ms": 1234}`.

`video_metadata_verifier`
: Optional callback override for video verification. The callback receives the resolved stored file path and should return a dict such as `{"width": 1920, "height": 1080, "fps": 30, "duration_ms": 5432, "codec": "h264"}`.

`soft_delete_relation_cleanup`
: Optional async hook called during logical delete. Signature:

```python
async def cleanup(session: AsyncSession, asset_id: int) -> None:
    ...
```

`purge_relation_cleanup`
: Optional sync hook called during purge. Signature:

```python
def cleanup(session: Session, asset_id: int) -> None:
    ...
```

## How Enabling Works

The generic assets feature is not enabled by default at the config object level.

Consumer projects can enable it in their config hook. `fast-domain` itself also enables it from its own `hook_config()` so the built-in runtime exposes the assets router, models, and tasks.

When enabled:

- router discovery includes `config.assets.router_path`
- model discovery includes `config.assets.model_location`
- task discovery includes resolved `config.get_task_packages()` (feature auto-add + deduplicate)

This means `config.py` alone is not the whole story. Final behavior depends on the config hook flow described in [Config Hook Guide](../config_hook.md).

Consumer projects can override the setting in their config hook when they want to enable the feature or customize related callbacks.

## Example Consumer Hook

```python
from dataclasses import dataclass


def hook_config(config: dataclass) -> dataclass:
    config.assets.enable = True
    config.assets.purge_retention_days = 7
    config.assets.verification_stale_after_hours = 24 * 14
    config.assets.youtube_api_key = "..."
    config.assets.task_packages = ["fast_domain.assets.tasks"]

    def audio_verifier(path):
        return {"duration_ms": 1234}

    def video_verifier(path):
        return {
            "width": 1920,
            "height": 1080,
            "fps": 30,
            "duration_ms": 5432,
            "codec": "h264",
        }

    async def soft_delete_cleanup(session, asset_id: int) -> None:
        # Delete or detach project-specific relations here.
        ...

    def purge_cleanup(session, asset_id: int) -> None:
        # Hard-delete project-specific relations here.
        ...

    config.assets.soft_delete_relation_cleanup = soft_delete_cleanup
    config.assets.purge_relation_cleanup = purge_cleanup
    config.assets.audio_metadata_verifier = audio_verifier
    config.assets.video_metadata_verifier = video_verifier
    return config
```

## Hook Placement Rule

The generic core stays asset-centric:

- Generic asset row lifecycle belongs in `fast-domain`
- Project relation cleanup belongs in the consumer project

If a behavior depends on project-only tables or relation meaning, inject it through the cleanup hooks instead of adding it to `fast_domain.assets`.

## YouTube Metadata Modes

There are two current modes:

1. `youtube_api_key` is set:
   The strategy calls YouTube Data API v3 unless `youtube_metadata_fetcher` is provided.
2. `youtube_api_key` is not set:
   The strategy still creates assets, but uses fallback metadata with empty title/channel and a derived thumbnail URL.

## Task Discovery Note

The asset tasks are discovered from `src/fast_domain/assets/tasks/assets/` and currently expose:

- `assets.purge`
- `assets.restore`
- `assets.verify`
- `assets.verify-failed`
- `assets.link.check-sites`
- `assets.link.sync-screenshots`
- `assets.link.sync-failed-screenshots`
- `assets.youtube.sync-thumbnails`
- `assets.youtube.sync-failed-thumbnails`

`assets.purge` accepts an optional `limit` parameter to cap the number of purge candidates handled in one execution.

`assets.restore` supports an interactive CLI flow when `asset_ids` is omitted, but non-interactive callers such as API execution should still pass `asset_ids` explicitly.

`assets.verify` supports:

- `asset_ids="1,2,3"` for explicit rechecks (bypasses balanced, processes given IDs directly)
- `limit` (optional, defaults to 100) for balanced execution
- balanced mode by default: fills half the quota with new items, remainder with stale
- cron execution at 03:30

`assets.link.check-sites` supports:

- `asset_ids="1,2,3"` for explicit checks (bypasses balanced)
- `limit` (default `50`) for balanced execution
- balanced mode by default: fills half the quota with new items, remainder with stale
- cron execution at 03:00

`assets.link.sync-screenshots` supports:

- `asset_ids="1,2,3"` for explicit screenshot syncs (bypasses balanced)
- `limit` (default `50`) for balanced execution
- balanced mode by default: fills half the quota with new items, remainder with stale
- cron execution at 05:00

`assets.youtube.sync-thumbnails` supports:

- `asset_ids="1,2,3"` for explicit thumbnail syncs (bypasses balanced)
- `limit` (default `100`) for balanced execution
- balanced mode by default: fills half the quota with new items, remainder with stale
- cron execution at 04:00

For create-time async verification, run the standard Arq worker entrypoint
`fast_domain.arq.worker.WorkerSettings`.

The current split is:

- `verify_asset_job`
  - normal Arq job for per-asset queue execution
- `assets.verify`
  - invoke task with `arq_cron` (03:30), balanced new + stale
- `assets.verify-failed`
  - invoke task with `arq_cron` (every 6 hours), retries failed records

Assets registers these through `src/fast_domain/assets/arq/arq_defs.py`.

When assets are enabled, `fast-domain` will load these tasks through the effective task discovery config.
