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

現在の generic `/assets` API は admin 限定です。

期待値:

- 未認証: `401`
- 認証済み user: `403`
- 認証済み admin: `200` / `201`

この方針は read / create / update / delete / restore / tag 操作を含む `/assets/*` 全体に適用します。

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
- API: `src/fast_domain/assets/api/asset_routes.py`
- Models: `src/fast_domain/assets/models/`
- Schemas: `src/fast_domain/assets/schemas/asset_item.py`
- Strategies: `src/fast_domain/assets/strategies/`
- Services: `src/fast_domain/assets/services/`
- Restore and purge tasks: `src/fast_domain/assets/tasks/assets.py`
- Verification worker: `src/fast_domain/assets/tasks/arq_worker.py`

## Sync Task Ingestion

For task, worker, and CLI flows that need to ingest image assets without going
through the HTTP API, use:

- `fast_domain.assets.services.sync_asset_ingestion_service.SyncAssetIngestionService`

Current scope:

- image ingestion from `bytes`
- image ingestion from URL with standard download guards
- create-or-link behavior for active duplicates
- `upload_kind="asset"` and `group` aware storage paths

Current duplicate policy:

- active duplicate: reuse the existing asset
- soft-deleted duplicate: reject until the old row is purged

This service is intentionally generic. Project-specific relation creation still
belongs in the consumer project.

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

`meta` remains an open JSON object, but task-based ingestion should prefer
stable keys when the source system needs later searchability or traceability.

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

## Recommended Reading Order

1. Read this file for the scope and invariants.
2. Read [Usage](./usage.md) for consumer-side enablement and operational expectations.
3. Read [Configuration](./configuration.md) to understand how the feature is enabled and extended.
4. Read [API And Lifecycle](./api_and_lifecycle.md) for request flows, endpoint behavior, delete/purge semantics, and tags.
5. Read [Upload Field Resolution](./upload_field_resolution.md) when client and server teams need a shared understanding of which upload fields are client-provided, server-derived, or later verified.

## Related Material

- [Config Hook Guide](../config_hook.md)
- [Testing Guide](../testing/README.md)
- [Asset Verification Runtime Design](../../issue/completed/014_asset_verification_runtime_design.md)
