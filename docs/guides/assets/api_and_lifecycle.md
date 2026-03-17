# Assets API And Lifecycle

This page documents the behavior currently implemented in `src/fast_domain/assets/api/asset_routes.py` and related services.

## API Surface

Base prefix:

```text
/assets
```

Asset item endpoints:

- `GET /assets/items`
- `GET /assets/items/{item_id}`
- `PUT /assets/items/{item_id}`
- `PATCH /assets/items/{item_id}`
- `DELETE /assets/items/{item_id}`
- `POST /assets/items/{item_id}/restore`

Current list query options:

- `q`
- `type`
- `order_by`
- `offset`
- `limit`
- `deleted_only`

`deleted_only=true` returns only soft-deleted assets.
Without it, `GET /assets/items` returns only active assets.

Asset item response payloads include `deleted_at`.

- active assets: `deleted_at = null`
- soft-deleted assets: `deleted_at = "<ISO 8601 timestamp>"`

Asset item response payloads also include verification fields:

- `verification_status`
- `verified_at`
- `verification_error`

Type-specific create endpoints:

- `POST /assets/audios`
- `POST /assets/videos`
- `POST /assets/images`
- `POST /assets/youtubes`
- `POST /assets/links`

Tag endpoints:

- `GET /assets/tags`
- `GET /assets/tags/{tag_id}`
- `POST /assets/tags`
- `PUT /assets/tags/{tag_id}`
- `PATCH /assets/tags/{tag_id}`
- `DELETE /assets/tags/{tag_id}`
- `POST /assets/items/{item_id}/tags`
- `DELETE /assets/items/{item_id}/tags/{tag_id}`

## Creation Flow

All create endpoints go through `AssetCreateService`, which delegates to a type strategy selected by `StrategyFactory`.

High-level flow:

1. Parse request payload.
2. Build canonical identity.
3. Reject duplicate identity, including soft-deleted rows.
4. Validate type-specific data.
5. Create `AssetItemModel`.
6. Create the type-specific detail row.
7. For audio and video assets, initialize `verification_status = "pending"`.
8. Commit and return a serialized asset response.
9. For audio and video assets, try to enqueue `verify_asset_job` when Arq is enabled.

## Type-Specific Create Behavior

### Audio

- Request type: `multipart/form-data`
- Required: `file`
- Optional: `title`, `duration_ms`, `note`, `meta`
- Identity: SHA-256 content hash
- Special behavior: if `title` is omitted, the filename is used to derive a fallback title
- Verification behavior: create-time metadata is provisional and the response starts with `verification_status = "pending"`

### Video

- Request type: `multipart/form-data`
- Required: `file`
- Optional: `title`, `width`, `height`, `fps`, `duration_ms`, `codec`, `note`, `meta`
- Identity: SHA-256 content hash
- Constraint: only `.mp4` files are accepted by the current strategy
- Special behavior: if `title` is omitted, the filename is used to derive a fallback title
- Verification behavior: create-time metadata is provisional and the response starts with `verification_status = "pending"`

### Image

- Request type: `multipart/form-data`
- Required: `file`
- Optional: `title`, `width`, `height`, `note`, `meta`
- Identity: SHA-256 content hash
- Special behavior: if `title` is omitted, the filename is used to derive a fallback title
- Special behavior: if `width == 0` or `height == 0`, dimensions are auto-detected from the uploaded image
- Verification behavior: generic image assets are `not_required` today

### YouTube

- Request type: JSON
- Required: `youtube_url`
- Optional: `title`, `note`, `meta`
- Identity: extracted `video_id`
- Special behavior:
  - if title is omitted, strategy uses fetched title
  - if no title is available, fallback title becomes `YouTube Video: {video_id}`
  - if no API key is configured, metadata fallback still allows creation

Accepted video ID URL forms today:

- `https://www.youtube.com/watch?v=VIDEO_ID`
- `https://youtu.be/VIDEO_ID`
- `https://www.youtube.com/embed/VIDEO_ID`

### Link

- Request type: JSON
- Required: `url`
- Optional: `title`, `link_type`, `site_name`, `description`, `note`, `meta`
- Identity: normalized URL
- Special behavior:
  - URL must be a valid `http` or `https` URL
  - URL metadata fetch tries to derive title, site name, and description
  - if title is omitted and metadata has no title, fallback title becomes `Link: {netloc}`
  - metadata fetch failure falls back to blank title/description and `site_name = netloc`

Current allowed link types come from `VALID_LINK_TYPES` in `src/fast_domain/assets/models/asset_item_link.py`:

- `official_site`
- `review`
- `reference`
- `goods`
- `wiki`
- `streaming`
- `news`
- `social`
- `other`

## Update Behavior

Updates use `PATCH` or `PUT /assets/items/{item_id}` with a common asset payload.

Current generic updates intentionally allow only these user-editable fields:

- `title`
- `note`

Type-specific detail fields such as `duration_ms`, `width`, `height`, `fps`, `codec`, `url`, `video_id`, and similar derived or identity-bearing values are not accepted by the generic update API.

Unknown or disallowed fields are rejected at request validation time.

The update flow applies the allowed common fields, rebuilds identity from the unchanged stored asset state, and then rechecks uniqueness before commit.

Examples:

```json
{
  "title": "Updated Title",
  "note": "Updated note"
}
```

After the common-field updates are applied, identity is rebuilt from the stored asset state and rechecked for uniqueness.

## Verification Lifecycle

Audio and video assets now use a two-step metadata model:

1. Create accepts client-provided metadata to keep upload latency low.
2. Background verification calculates server-side metadata from the stored file.
3. If server-calculated values differ, the asset detail row is overwritten with server values.
4. Each verification attempt writes an audit row to `asset_item_verification_logs`.

Current status values:

- `not_required`
- `pending`
- `verified`
- `mismatch`
- `verification_failed`

Current task and worker entry points:

- invoke task: `verify_assets`
- ARQ job: `verify_asset_job`

Current task modes:

- `pending`
- `failed`
- `stale`
- `all`

## Delete, Restore, And Purge

### Soft Delete

`DELETE /assets/items/{item_id}` performs logical delete only.

Current behavior:

1. Load the asset.
2. Mark it deleted with `SoftDeletableMixin.soft_delete()`.
3. Run optional `soft_delete_relation_cleanup`.
4. Commit.

Effects:

- the row remains in the database
- duplicate identity checks still see the deleted row
- file content is not removed at this stage
- `GET /assets/items` no longer returns the row unless `deleted_only=true` is requested

### Restore

`POST /assets/items/{item_id}/restore` restores a soft-deleted asset.

Current behavior:

1. Load the asset including deleted rows.
2. Reject the request if the asset is already active.
3. Clear `deleted_at` with `SoftDeletableMixin.restore()`.
4. Commit.

Effects:

- the row becomes visible to normal reads again
- the canonical identity stays the same
- the owned file is still available because soft delete never removed it

Current limitation:

- restore only affects the generic asset row
- if a consumer project removed or detached project-side relations during soft delete, those relations are not rebuilt automatically by the generic restore flow

The task-side restore flow is exposed as `restore_assets`.

- when `asset_ids` is provided, it restores those IDs
- when `asset_ids` is omitted in an interactive terminal, it prints the current soft-deleted assets and prompts for list-number selection
- in non-interactive execution, `asset_ids` is still required so the task does not block waiting for input

### Purge

Purge is not part of the HTTP API. It is handled by `AssetPurgeService` and the `purge_assets` task.

Task-side notes:

- `purge_assets(limit=...)` can cap how many purge candidates are processed in one run
- when `limit` is omitted, the task processes all current purge candidates

Current purge behavior:

1. Find assets soft-deleted before the retention cutoff.
2. Optionally run `purge_relation_cleanup`.
3. Delete owned file for file-backed assets if it exists.
4. Hard-delete the asset row.

File deletion currently applies to:

- `audio`
- `video`
- `voice`
- `image`

Non-file assets such as `youtube` and `link` do not delete files during purge.

## Identity Rules

Identity building lives in `AssetIdentityService`.

### File-Backed Assets

- identity type: `content_hash`
- identity key: SHA-256 hash of file bytes

### YouTube

- identity type: `video_id`
- identity key: extracted YouTube video ID

### Link

- identity type: `normalized_url`
- identity key: normalized URL

Current link normalization rules:

- lowercase scheme and host
- default missing scheme to `https`
- trim trailing slash except root path
- remove fragment
- keep query parameters except `utm_*`

Example:

```text
https://example.com/identity?a=1&utm_source=test
```

normalizes to:

```text
https://example.com/identity?a=1
```

## Tags

Tags are generic and reusable across assets.

Current tag behavior:

- `POST /assets/tags` creates a tag with unique `name`
- `POST /assets/items/{item_id}/tags` adds tags by name
- missing tags are auto-created during add
- already attached tags are skipped
- `DELETE /assets/items/{item_id}/tags/{tag_id}` removes one association

The service also has `set_tags()` for replace-all semantics, but there is no dedicated HTTP endpoint for that today.

## Example Requests

Create image:

```bash
curl -X POST http://localhost:8110/assets/images \
  -F "file=@cover.png" \
  -F "title=Cover" \
  -F "width=0" \
  -F "height=0" \
  -F "meta={\"role\":\"cover\"}"
```

Note: multipart `meta` must be a JSON object string.

Create YouTube asset:

```bash
curl -X POST http://localhost:8110/assets/youtubes \
  -H "Content-Type: application/json" \
  -d "{\"youtube_url\":\"https://www.youtube.com/watch?v=dQw4w9WgXcQ\",\"meta\":{\"category\":\"music\"}}"
```

Create link asset:

```bash
curl -X POST http://localhost:8110/assets/links \
  -H "Content-Type: application/json" \
  -d "{\"url\":\"https://example.com/official\",\"link_type\":\"official_site\"}"
```

Update link asset:

```bash
curl -X PATCH http://localhost:8110/assets/items/1 \
  -H "Content-Type: application/json" \
  -d "{\"title\":\"Updated title\",\"note\":\"Updated note\"}"
```

Soft delete asset:

```bash
curl -X DELETE http://localhost:8110/assets/items/1
```

Restore soft-deleted asset:

```bash
curl -X POST http://localhost:8110/assets/items/1/restore
```

## Known Current Gaps

- There is no generic HTTP create endpoint for `voice`.
- The link and YouTube strategies still mix validation, identity, and metadata adapter responsibilities.
- Purge is task/service driven, not exposed as an HTTP endpoint.
- Restore does not recreate consumer-project relations removed during soft delete hooks.
