# Assets Usage

This page explains how a consumer project should enable and use `fast_domain.assets`.

## When To Use This Feature

Use `fast_domain.assets` when the consumer project needs a generic asset store with:

- typed asset records for `audio`, `video`, `image`, `youtube`, and `link`
- soft delete and later purge
- soft delete, restore, and later purge
- canonical identity checks
- reusable tags
- project-specific relation cleanup injected through hooks

Do not use the generic core for project-only relation meaning such as `thumbnail`, `pv`, or custom join tables. Keep that in the consumer project.

## Enable The Feature

The feature is off by default. Enable it in the consumer project's config hook.

```python
from dataclasses import dataclass


def hook_config(config: dataclass) -> dataclass:
    config.assets.enable = True
    config.assets.purge_retention_days = 7
    return config
```

For the config fields and hook signatures, see [configuration.md](./configuration.md).

## What Gets Enabled

When `config.assets.enable = True`:

- `/assets` routes are added through `config.assets.router_path`
- asset models are included through `config.assets.model_location`
- asset tasks can be discovered through `config.assets.task_packages`

This means a consumer project usually only needs the config hook change unless it also wants custom cleanup or YouTube metadata overrides.

Audio and video verification is also configurable:

- create endpoints stay lightweight and return provisional metadata
- the built-in verifier uses `ffprobe`
- projects can replace that logic with `audio_metadata_verifier` and `video_metadata_verifier`

## Supported Create Flows

Current generic create endpoints:

- `POST /assets/audios`
- `POST /assets/videos`
- `POST /assets/images`
- `POST /assets/youtubes`
- `POST /assets/links`

Current generic update/read/delete endpoints:

- `GET /assets/items`
- `GET /assets/items/{item_id}`
- `PATCH /assets/items/{item_id}`
- `PUT /assets/items/{item_id}`
- `DELETE /assets/items/{item_id}`
- `POST /assets/items/{item_id}/restore`

List filtering notes:

- `GET /assets/items` returns active assets only
- `GET /assets/items?deleted_only=true` returns soft-deleted assets only
- there is no generic mode that mixes active and deleted assets in one response today

Tag endpoints also exist under `/assets/tags` and `/assets/items/{item_id}/tags`.

## Minimal Usage Examples

Create a link asset:

```bash
curl -X POST http://localhost:8110/assets/links \
  -H "Content-Type: application/json" \
  -d "{\"url\":\"https://example.com/official\"}"
```

Create a YouTube asset:

```bash
curl -X POST http://localhost:8110/assets/youtubes \
  -H "Content-Type: application/json" \
  -d "{\"youtube_url\":\"https://www.youtube.com/watch?v=dQw4w9WgXcQ\"}"
```

Create an image asset:

```bash
curl -X POST http://localhost:8110/assets/images \
  -F "file=@cover.png" \
  -F "title=Cover" \
  -F "width=0" \
  -F "height=0"
```

For file-backed create endpoints (`/assets/audios`, `/assets/videos`, `/assets/images`):

- `file` is required
- `title` is optional
- if `title` is omitted, the API derives a fallback title from the uploaded filename

For audio and video assets, the response also includes verification state:

- new uploads start as `verification_status = "pending"`
- later verification updates the row to `verified`, `mismatch`, or `verification_failed`

`meta` handling:

- JSON create endpoints expect `meta` as an object
- multipart create endpoints expect `meta` as a JSON object string

If multipart `meta` is not a JSON object string, the API returns `400`.

## Identity Rules Consumers Must Understand

Duplicate prevention is identity-based, not title-based.

- file-backed assets: `content_hash`
- `youtube`: `video_id`
- `link`: `normalized_url`

Important consequences:

- duplicate title is allowed
- duplicate identity is rejected
- soft-deleted rows still reserve their identity
- the same identity becomes reusable only after purge removes the old row

## Delete, Restore, And Purge Semantics

`DELETE /assets/items/{id}` is always logical delete.

That operation:

- marks the row deleted
- keeps the row in the database
- does not remove the owned file

Physical deletion is handled by purge:

- `AssetPurgeService`
- `fast_domain.assets.tasks.assets.purge_assets`

`purge_assets` also accepts `limit` when an operator wants to process purge candidates in smaller batches.

Logical restore is handled by:

- `POST /assets/items/{id}/restore`
- `fast_domain.assets.tasks.assets.restore_assets`

`restore_assets` accepts `asset_ids="1,2,3"` in non-interactive contexts.
If `asset_ids` is omitted in an interactive terminal, the task prints the current soft-deleted assets and lets the operator choose by list number.

Metadata verification is handled by:

- `fast_domain.assets.tasks.assets.verify_assets`
- `fast_domain.assets.tasks.arq_worker.verify_asset_job`

Recommended operating pattern:

1. Let create return quickly with pending verification for audio/video.
2. Run an ARQ worker for create-time verification when Arq is enabled.
3. Schedule `verify_assets --mode pending`, `--mode failed`, or `--mode stale` as needed.

Restore currently means:

- the asset row becomes active again
- `deleted_at` is cleared
- the owned file remains available because soft delete never removed it

Restore does not currently rebuild consumer-project relations that were detached or deleted by project-side soft delete hooks.

If the consumer project needs project-specific relation cleanup, inject it with:

- `config.assets.soft_delete_relation_cleanup`
- `config.assets.purge_relation_cleanup`

## YouTube And Link Metadata

The generic core can fill metadata for `youtube` and `link`.

Current behavior:

- YouTube metadata can use `youtube_api_key` or `youtube_metadata_fetcher`
- Link metadata is fetched from the target page and falls back to netloc-based values
- create flows use async-safe metadata fetch paths

Consumer projects should not depend on strategy instance global state. If custom metadata behavior is needed, provide it through config.

## Consumer Project Responsibilities

The consumer project should own:

- project-specific relation tables
- relation cleanup implementations
- project-specific role semantics
- authorization rules around asset usage
- any workflow that derives new business entities from assets

The generic core should own:

- asset row lifecycle
- duplicate prevention
- generic tag operations
- purge of owned files

## Recommended Integration Pattern

1. Enable assets in config hook.
2. Add cleanup hooks only if the project has extra relations to assets.
3. Use generic `/assets` endpoints for create, read, update, delete.
4. Keep project-specific orchestration in the consumer project.
5. If you need test overrides for metadata, patch async metadata fetch or inject config callbacks.

## Related Pages

- [README.md](./README.md)
- [configuration.md](./configuration.md)
- [api_and_lifecycle.md](./api_and_lifecycle.md)
