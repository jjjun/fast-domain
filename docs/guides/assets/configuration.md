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
- `youtube_api_key`
- `youtube_metadata_fetcher`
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
    youtube_api_key=None,
    youtube_metadata_fetcher=None,
    soft_delete_relation_cleanup=None,
    purge_relation_cleanup=None,
)
```

## What Each Field Means

`enable`
: Enables the feature. When true, `FastDomainConfig.get_router_paths()` appends `config.assets.router_path`, and `fast_domain.config_hook.apply_model_settings()` appends `config.assets.model_location` to `model_locations`.

`router_path`
: Package path scanned for routers. The default package exposes the `/assets` router.

`model_location`
: Package path scanned for SQLAlchemy models.

`task_packages`
: Task package list for invoke discovery. Use `get_task_packages()` when the value may be a string or list.

`purge_retention_days`
: Soft-deleted assets become purge candidates after this many days.

`youtube_api_key`
: Optional YouTube Data API key. When omitted, YouTube assets still work, but metadata falls back to minimal values derived from the URL and video ID.

`youtube_metadata_fetcher`
: Optional callback override for YouTube metadata lookup. The current strategy passes `video_id` into this callback and expects a dict containing fields such as `title`, `channel_name` or `channel_title`, `duration_ms` or `duration_seconds`, and `thumbnail_url`.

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

The assets feature is not enabled by default. Consumer projects are expected to set `config.assets.enable = True` in their config hook.

When enabled:

- router discovery includes `config.assets.router_path`
- model discovery includes `config.assets.model_location`
- task discovery can include `config.assets.task_packages`

This means `config.py` alone is not the whole story. Final behavior depends on the config hook flow described in [Config Hook Guide](../config_hook.md).

## Example Consumer Hook

```python
from dataclasses import dataclass


def hook_config(config: dataclass) -> dataclass:
    config.assets.enable = True
    config.assets.purge_retention_days = 7
    config.assets.youtube_api_key = "..."
    config.assets.task_packages = ["fast_domain.assets.tasks"]

    async def soft_delete_cleanup(session, asset_id: int) -> None:
        # Delete or detach project-specific relations here.
        ...

    def purge_cleanup(session, asset_id: int) -> None:
        # Hard-delete project-specific relations here.
        ...

    config.assets.soft_delete_relation_cleanup = soft_delete_cleanup
    config.assets.purge_relation_cleanup = purge_cleanup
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

The asset lifecycle tasks live in `src/fast_domain/assets/tasks/assets.py` and currently expose:

- `purge_assets`
- `restore_assets`

`purge_assets` accepts an optional `limit` parameter to cap the number of purge candidates handled in one execution.

`restore_assets` supports an interactive CLI flow when `asset_ids` is omitted, but non-interactive callers such as API execution should still pass `asset_ids` explicitly.

If a consumer project wants this task loaded through the task system, it should ensure assets task packages are included in the effective task discovery config.
