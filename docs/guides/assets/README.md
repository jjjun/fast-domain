# Assets Guide

`fast_domain.assets` is the generic asset feature extracted from `mine-py` and maintained in `fast-domain`.

This guide is the entry point for the current implementation. It focuses on what exists today in code, not on the pre-migration shape.

## What This Feature Owns

- Generic asset models and typed detail models
- Generic `/assets` API
- Asset create, read, update, soft delete, restore, purge, and tag services
- Canonical identity rules for duplicate prevention
- Asynchronous verification workflow for audio and video metadata
- Optional project-side cleanup hooks for delete and purge
- Optional YouTube metadata integration

## What This Feature Does Not Own

- Project-specific relation semantics such as `ani_video_asset_link`
- Project-specific role meanings such as `thumbnail`, `pv`, `official_site`
- Project-specific cleanup implementations
- Voice generation workflows from consumer projects

## Current Asset Types

The core model supports these asset types:

- `audio`
- `video`
- `image`
- `youtube`
- `link`

Current generic create endpoints exist for:

- `audio`
- `video`
- `image`
- `youtube`
- `link`

## API Access Policy

The generic `/assets` API is currently admin-only.

Expected behavior:

- unauthenticated: `401`
- authenticated non-admin user: `403`
- authenticated admin: `200` / `201`

This applies to the generic `/assets/*` read / create / update / delete / restore / tag flows.

## Design Rules

The current implementation follows these rules:

1. `DELETE /assets/items/{id}` is always a soft delete.
2. Restore only clears the generic asset soft-delete state.
3. Purge is the physical delete operation.
4. Purge removes the DB row and owned file for file-backed assets.
5. Project-specific cleanup is injected with hooks, not embedded in the generic core.
6. Identity is canonical and checked against active and soft-deleted records.
7. Generic asset updates only allow user-editable common fields such as `title` and `note`.

Identity rules:

- File-backed assets (`audio`, `video`, `image`): `content_hash`
- `youtube`: `video_id`
- `link`: `normalized_url`

Because identity uniqueness checks include soft-deleted rows, re-creating an asset with the same identity after logical delete is rejected until purge removes the old row.

## Main Components

- Config: `src/fast_domain/assets/config.py`
- API: `src/fast_domain/assets/api/routes.py`
- Models: `src/fast_domain/assets/models/`
- Schemas: `src/fast_domain/assets/schemas/asset_item.py`
- Strategies: `src/fast_domain/assets/strategies/`
- Services: `src/fast_domain/assets/services/`
- Invoke tasks: `src/fast_domain/assets/tasks/assets.py`
- Arq definitions: `src/fast_domain/assets/tasks/arq_defs.py`

## Verification Runtime Split

The current verification runtime is intentionally split between one normal Arq job and two invoke task cron jobs.

### Normal job: per-asset verification

`verify_asset_job` remains a normal Arq job.

Use this path when a specific asset should be verified after create or update, for example:

- upload completed
- a single asset needs to be re-checked
- application code wants `enqueue_job("verify_asset_job", asset_id=...)`

This is registered from [`src/fast_domain/assets/tasks/arq_defs.py`](../../../src/fast_domain/assets/tasks/arq_defs.py).

### Task cron: maintenance verification

`verify_failed_assets` and `verify_stale_assets` are now invoke tasks with `arq_cron` metadata.

They are used for scheduled maintenance because they are operational tasks rather than per-item queue jobs.

Current shape:

```python
from fast_domain.invoke import task


@task(track=True, arq_cron={"minute": 0})
def verify_failed_assets(c):
    ...


@task(track=True, arq_cron={"hour": 3, "minute": 30})
def verify_stale_assets(c):
    ...
```

These tasks are discovered from the assets task package and automatically registered into the worker when `arq_cron` metadata is present.

## Why This Split Exists

This split is the intended pattern for consumer projects too.

- Use a normal Arq job when the unit of work is queue-driven and parameterized.
- Use invoke task cron when the unit of work is scheduled maintenance and also useful as a manual operational task.

For assets specifically:

- `verify_asset_job`
  - queue-driven
  - takes `asset_id`
  - stays as Arq job
- `verify_failed_assets`
  - periodic retry of failed records
  - no external enqueue contract
  - better as task cron
- `verify_stale_assets`
  - periodic refresh of stale records
  - no external enqueue contract
  - better as task cron

## Sync Task Ingestion

For task, worker, and CLI flows that need to ingest image assets without going through the HTTP API, use:

- `fast_domain.assets.services.sync_asset_ingestion_service.SyncAssetIngestionService`

Current scope:

- image ingestion from `bytes`
- image ingestion from URL with standard download guards
- create-or-link behavior for active duplicates
- `upload_kind="asset"` and `group` aware storage paths

Current duplicate policy:

- active duplicate: reuse the existing asset
- soft-deleted duplicate: reject until the old row is purged

This service is intentionally generic. Project-specific relation creation still belongs in the consumer project.

Current responsibility split:

- `SyncAssetIngestionService`
  - task / worker / CLI entry point
  - download guards for URL ingestion
  - create-or-link policy for duplicates
- image strategy / lower-level create flow
  - image validation rules
  - dimension resolution
  - detail-model construction
  - persistence of the new image asset

## Recommended Metadata Keys For Task Ingestion

`meta` remains an open JSON object, but task-based ingestion should prefer stable keys when the source system needs later searchability or traceability.

Recommended keys:

```json
{
  "source_domain": "ani_dani",
  "source_kind": "detail_key_visual | episode_thumbnail",
  "source_ref_type": "ani_dani_item_detail | ani_dani_item_episode",
  "source_ref_id": 123,
  "source_url": "https://...",
  "ingest_run_id": "optional",
  "ingested_by": "task:ani-dani.sync-assets"
}
```

## Current List Semantics

`GET /assets/items` defaults to active assets only.

Current supported list modes:

- default: active assets only
- `deleted_only=true`: soft-deleted assets only

There is no generic `include_deleted` mode in the HTTP API today.

Asset item responses now include `deleted_at`.

- active assets return `deleted_at = null`
- soft-deleted assets return the deletion timestamp in ISO 8601 format

## Document Map

- [Usage](./usage.md)
- [Configuration](./configuration.md)
- [API And Lifecycle](./api_and_lifecycle.md)
- [Upload Field Resolution](./upload_field_resolution.md)
- [Arq Guide](../arq/README.md)
- [Arq Registry / `arq_defs` Guide](../arq/arq_registry_and_defs.md)

## Recommended Reading Order

1. Read this file for the scope and invariants.
2. Read [Usage](./usage.md) for consumer-side enablement and operational expectations.
3. Read [Configuration](./configuration.md) to understand how the feature is enabled and extended.
4. Read [API And Lifecycle](./api_and_lifecycle.md) for request flows, endpoint behavior, delete/purge semantics, and tags.
5. Read [Arq Registry / `arq_defs` Guide](../arq/arq_registry_and_defs.md) when extending asset background work.
6. Read [Upload Field Resolution](./upload_field_resolution.md) when client and server teams need a shared understanding of which upload fields are client-provided, server-derived, or later verified.

## Related Material

- [Config Hook Guide](../config_hook.md)
- [Testing Guide](../testing/README.md)
- [Asset Verification Runtime Design](../../issue/completed/014_asset_verification_runtime_design.md)
