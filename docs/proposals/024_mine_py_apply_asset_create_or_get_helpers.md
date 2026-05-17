# Proposal #024: mine-py apply asset create-or-get helpers

## Metadata

| Item | Value |
|------|---|
| ID | 024 |
| Target package | `mine-py` |
| Type | `migration / contract` |
| Status | `proposed` |
| Created | 2026-05-17 |
| Updated | 2026-05-17 |

---

## Summary

fast-domain issue #131 added the generic asset create-or-get APIs that were
previously carried as temporary mine-py helpers. `mine-py` should update its
`submod/fast-domain`, replace the temporary helper imports, and keep only
mine-py-specific metadata helpers locally.

The affected mine-py domains are `clip_anchor`, `video_studio`, and
`zoo_media`. The migration is mostly mechanical, but it needs two contract
checks: fast-domain uses `video_url` instead of mine-py helper's `youtube_url`,
and the new fast-domain helper does not accept a project-side `channel_name`
override.

---

## Background

`mine-py/docs/proposals/043_fast_domain_asset_create_helpers.md` proposed
moving `src/mine_py/assets/asset_create_helpers.py` into fast-domain because the
created records are generic `AssetItemModel`, `AssetItemYoutubeModel`, and
`AssetItemLinkModel` records.

fast-domain now exposes:

- `AssetIdentityService.find_existing_asset(...)`
- `AssetCreateService.get_or_create_youtube_asset(...)`
- `AssetCreateService.get_or_create_link_asset(...)`
- `YoutubeStrategy.extract_video_id(...)`
- `YoutubeStrategy.is_valid_video_id(...)`

This proposal is kept in fast-domain because the remaining work is in the
downstream project that consumes these APIs.

---

## Current state and problem

### Current state

- `mine-py` still imports `src.mine_py.assets.asset_create_helpers` from:
  - `src/domains/clip_anchor/services/clip_anchor_sync_service.py`
  - `src/domains/video_studio/services/video_studio_youtube_asset_service.py`
  - `src/domains/zoo_media/services/zoo_news_intake_service.py`
- `tests/domains/zoo_media/test_services.py` imports
  `extract_youtube_video_id` through `zoo_news_intake_service`.
- `src/mine_py/assets/asset_create_helpers.py` duplicates logic that now exists
  in fast-domain.
- `source_created_at_meta(...)` is still mine-py-specific metadata composition;
  fast-domain does not provide this helper.

### Problem

Keeping the mine-py helper after fast-domain has the canonical implementation
keeps two copies of the same identity and creation rules. That can reintroduce
the drift issue this migration was intended to remove, especially around:

- active vs soft-deleted asset reuse
- `AssetType` filtering during identity lookup
- YouTube URL parsing
- YouTube / link metadata fallback behavior
- preserving the first registrant's `AssetItemModel.source`

There are also small API differences to handle during migration:

- mine-py helper accepts `youtube_url=...`; fast-domain accepts `video_url=...`.
- mine-py helper accepts `channel_name=...`; fast-domain currently uses fetched
  metadata and does not accept a caller override.
- mine-py helper exposes convenience wrappers such as
  `extract_youtube_video_id(...)`, `is_youtube_url(...)`, and
  `find_existing_youtube_asset(...)`; fast-domain exposes lower-level public
  methods instead.

---

## Proposed change

### Proposal

Update `mine-py` to consume the fast-domain public APIs directly.

Suggested import replacements:

```python
from fast_domain.assets.services import AssetCreateService, AssetIdentityService
from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.strategies.youtube_strategy import YoutubeStrategy
```

Suggested call replacements:

```python
asset, metadata = await AssetCreateService().get_or_create_youtube_asset(
    session,
    source="zoo_media",
    video_url=youtube_url,
    video_id=video_id,
)

asset, metadata = await AssetCreateService().get_or_create_link_asset(
    session,
    url=url,
    source="zoo_media",
    link_type="news",
)
```

Replace YouTube URL helpers with:

```python
video_id = YoutubeStrategy.extract_video_id(url)
is_youtube = video_id is not None
```

Replace `find_existing_youtube_asset(...)` with a small local wrapper or inline
lookup:

```python
identity_type, identity_key = AssetIdentityService.build_youtube_identity(video_id)
asset = AssetIdentityService.find_existing_asset(
    session,
    identity_type=identity_type,
    identity_key=identity_key,
    type=AssetType.YOUTUBE,
)
```

Keep `source_created_at_meta(...)` in mine-py, either near the calling domain or
in a small mine-py-local utility, because it is project metadata composition and
not part of the generic fast-domain asset contract.

### Per-domain notes

`zoo_media`:

- Replace `extract_youtube_video_id` and `is_youtube_url` with
  `YoutubeStrategy.extract_video_id`.
- Replace `get_or_create_youtube_asset` / `get_or_create_link_asset` calls with
  `AssetCreateService()` methods.
- Update `_create_or_get_youtube_asset(...)` to pass `video_url=youtube_url`.
- Update `tests/domains/zoo_media/test_services.py` to import/test
  `YoutubeStrategy.extract_video_id` or only test `detect_intake_type(...)`.

`clip_anchor`:

- Replace `extract_youtube_video_id` with `YoutubeStrategy.extract_video_id`.
- Replace `find_existing_youtube_asset` with
  `AssetIdentityService.find_existing_asset(...)`.
- Replace `get_or_create_youtube_asset` with
  `AssetCreateService().get_or_create_youtube_asset(...)` and pass
  `video_url=record.video_url`.
- Keep local `source_created_at_meta(CLIP_ANCHOR_SOURCE)` behavior.
- Review the existing `channel_name=record.channel_name` call. If preserving
  client-supplied channel names in newly created generic YouTube asset rows is
  required, add a fast-domain follow-up issue to support an optional
  `channel_name` override. Otherwise remove that keyword and let fast-domain
  metadata determine `asset.youtube.channel_name`.

`video_studio`:

- Replace `get_or_create_youtube_asset` with
  `AssetCreateService().get_or_create_youtube_asset(...)` and pass
  `video_url=youtube_url`.
- Keep `_asset_meta(...)` or an equivalent local metadata helper for
  `source_created_at_meta("youtube")`.

### Non-goals

- Do not move mine-py domain relation creation into fast-domain.
- Do not change `clip_anchor`, `zoo_media`, or `video_studio` domain tables.
- Do not change existing asset rows.
- Do not add another project-side generic asset helper that reimplements
  fast-domain identity or creation logic.

---

## Impact

### Impact on target package

`mine-py` needs source changes in the three consuming domains and tests that
currently reference the temporary helper. After migration, the temporary helper
file can either be deleted or reduced to mine-py-specific metadata helpers only.

Expected behavior should remain the same for:

- reusing active generic assets
- not reusing soft-deleted generic assets
- preserving existing asset `source`
- creating `AssetItemYoutubeModel` / `AssetItemLinkModel` rows
- link metadata fetch failure fallback

Potential behavior difference:

- `clip_anchor` may no longer force `AssetItemYoutubeModel.channel_name` from
  the sync record when YouTube metadata is empty. Decide whether this is
  acceptable before deleting the old helper. If not acceptable, fast-domain
  should add an optional `channel_name` argument to
  `get_or_create_youtube_asset(...)`.

### Impact on fast-domain

No implementation change is required for the basic migration. fast-domain
already provides the public APIs and documents them in:

- `docs/guides/assets/usage.md`
- `docs/guides/assets/api_and_lifecycle.md`

If mine-py requires the `channel_name` override for compatibility, create a new
fast-domain issue rather than reintroducing a downstream helper copy.

---

## Migration or rollout notes

Suggested rollout:

1. Update `mine-py/submod/fast-domain` to a revision that includes issue #131.
2. Replace `src.mine_py.assets.asset_create_helpers` imports in the three
   domains.
3. Rename `youtube_url=` keyword calls to `video_url=`.
4. Remove or localize `source_created_at_meta(...)`.
5. Decide the `clip_anchor` `channel_name` override behavior.
6. Delete `src/mine_py/assets/asset_create_helpers.py` if no longer used.
7. Close or update `mine-py/docs/proposals/043_fast_domain_asset_create_helpers.md`.

Suggested verification:

```bash
poetry run pytest tests/domains/zoo_media/test_services.py -q
poetry run pytest tests/domains/clip_anchor -q
poetry run pytest tests/domains/video_studio -q
```

If the mine-py runtime environment is available, also run the affected intake /
sync flows against a real DB:

- zoo_media URL intake for YouTube and article URLs
- clip_anchor pending YouTube asset attach processing
- video_studio YouTube asset create/link flow

---

## Related files

- `fast-domain/src/fast_domain/assets/services/asset_create_service.py`
- `fast-domain/src/fast_domain/assets/services/asset_identity_service.py`
- `fast-domain/src/fast_domain/assets/strategies/youtube_strategy.py`
- `fast-domain/docs/guides/assets/usage.md`
- `fast-domain/docs/guides/assets/api_and_lifecycle.md`
- `fast-domain/docs/issues/completed/131_asset_create_or_get_helpers_for_youtube_and_link.md`
- `mine-py/src/mine_py/assets/asset_create_helpers.py`
- `mine-py/src/domains/clip_anchor/services/clip_anchor_sync_service.py`
- `mine-py/src/domains/video_studio/services/video_studio_youtube_asset_service.py`
- `mine-py/src/domains/zoo_media/services/zoo_news_intake_service.py`
- `mine-py/tests/domains/zoo_media/test_services.py`
- `mine-py/docs/proposals/043_fast_domain_asset_create_helpers.md`

---

## Discussion log

### 2026-05-17

- Checked mine-py helper and current consumers after fast-domain issue #131 was
  implemented.
- Found required migration points in `clip_anchor`, `video_studio`, and
  `zoo_media`.
- Identified the `youtube_url` -> `video_url` keyword rename and the
  `channel_name` override as the only non-mechanical compatibility concerns.
- Decided this should remain a downstream proposal until mine-py updates its
  submodule and removes the temporary helper.

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
