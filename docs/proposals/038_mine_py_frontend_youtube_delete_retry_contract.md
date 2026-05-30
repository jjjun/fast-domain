# Proposal #038: mine-py and frontend adopt YouTube download delete retry contract

## Metadata

| Item | Value |
|------|---|
| ID | 038 |
| Target package | `mine-py / frontend` |
| Type | `contract / migration / verification` |
| Status | `proposed` |
| Created | 2026-05-30 |
| Updated | 2026-05-30 |

---

## Summary

fast-domain issue #165 changed the active YouTube downloaded-media delete path so
transient Windows file locks are retried server-side before returning `409
Conflict`. This proposal communicates the new contract to `mine-py` and the
frontend that calls `DELETE /assets/youtubes/{item_id}/download`.

There is no API path, payload, response schema, or status-code migration. The
visible change is behavioral: a short-lived file lock immediately after media
preview should usually be absorbed by fast-domain, while real state conflicts and
file locks that outlive the bounded retry still return `409`.

---

## Background

Downloaded YouTube media is served by fast-domain through Starlette
`FileResponse`:

- `GET /assets/{item_id}/download`
- `GET /assets/{item_id}/download/audio`
- `GET /assets/{item_id}/download/video`

On Windows, a delete requested immediately after preview can race with a still
open file handle from the same fast-domain process. Before issue #165,
`delete_youtube_download_files()` called `Path.unlink()` once and mapped the
first `OSError` to `YoutubeDownloadFileDeletionError`, which the API returned as
`409 Conflict`.

Issue #165 added a shared bounded `unlink_with_retry()` helper and routed the
YouTube delete path through it. The retry policy matches the existing asset purge
behavior: default `attempts=6`, `delay=0.25s`.

---

## Current state and problem

### Current state

- fast-domain has implemented issue #165.
- `DELETE /assets/youtubes/{item_id}/download` still rejects `queued`,
  `processing`, and `manual` states with `409`.
- The endpoint still preserves DB download state when physical deletion fails.
- The endpoint now retries transient physical file deletion failures before
  surfacing the file-lock `409`.
- fast-domain verification passed:
  - `uv run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov`
  - `uv run e2e all`

### Problem

`mine-py` and frontend behavior may still assume that any post-preview
file-lock `409` must be handled primarily by client-side delay/retry. That was a
reasonable workaround before issue #165, but it is no longer the primary
contract.

The downstream projects need to know:

- which fast-domain revision to consume
- that no client API shape change is required
- that state-conflict `409` and exhausted file-lock `409` are still possible
- which verification should run after updating fast-domain

---

## Proposed change

### Proposal

Adopt the fast-domain issue #165 behavior in downstream projects.

For `mine-py`:

- Update `mine-py/submod/fast-domain` or the equivalent dependency reference to
  a revision containing issue #165.
- Refresh the lock/install state if `mine-py` pins fast-domain through a lockfile.
- Run the asset / YouTube runtime checks that exercise downloaded media delivery
  and delete.
- Do not add project-side file deletion logic for this case; fast-domain owns the
  downloaded media files and now owns the bounded retry.

For the frontend:

- Keep using `DELETE /assets/youtubes/{item_id}/download`.
- Keep unmounting or disabling the media preview before delete. This still
  reduces real file-lock duration and is compatible with server-side retry.
- Treat a successful delete as before: refetch or update the YouTube asset state
  so download URLs and sizes disappear.
- Treat `409` as still meaningful:
  - `queued`, `processing`, or `manual` means a state conflict; refetch and show
    the current download state.
  - detail containing the existing file deletion message means the server
    retried but the file was still in use or delete permission was denied; ask
    the user to close the preview/player and retry.
- Client-side retry may remain as a defensive fallback, but it should not be
  required for the common post-preview race once the fast-domain update is
  deployed.

### Non-goals

- Do not add a new delete-pending lifecycle state.
- Do not change the frontend endpoint path or payload.
- Do not change YouTube download state-machine guards for `queued`,
  `processing`, or `manual`.
- Do not require a new machine-readable error code in this rollout. That can be a
  separate contract improvement if the frontend needs stronger classification.

---

## Impact

### Impact on target package

`mine-py` impact:

- Dependency/submodule update is required to pick up the fast-domain fix.
- Runtime verification should include YouTube downloaded media delivery and
  deletion.
- No mine-py database migration is expected.
- No mine-py API wrapper change is expected unless it has tests that assert an
  immediate file-lock `409`.

Frontend impact:

- No endpoint or schema migration is expected.
- Existing delete UI should become less likely to show transient `409` after
  preview.
- Error handling should continue to distinguish state conflicts from exhausted
  file-lock failures by message/detail until a stronger error code exists.
- Any artificial delay before calling delete can be reviewed. Keeping it is safe,
  but it should be treated as UX smoothing rather than the correctness mechanism.

### Impact on fast-domain

- fast-domain issue #165 is complete.
- The guide contract was updated in
  `docs/guides/assets/api_and_lifecycle.md`.
- No further fast-domain work is required for this rollout.

---

## Migration or rollout notes

Suggested `mine-py` rollout:

1. Update the fast-domain dependency/submodule to a revision containing issue
   #165.
2. Refresh the dependency lock/install state.
3. Run the relevant `mine-py` asset and YouTube tests.
4. Run a Windows or Windows-equivalent runtime check when possible:

```bash
uv run e2e youtube
```

If `mine-py` uses its own wrapper for fast-domain runtime E2E, run the wrapper
that covers:

- create YouTube asset
- download media
- preview or fetch downloaded media
- delete downloaded media
- verify download fields are reset

Suggested frontend rollout:

1. Confirm the backend environment is using the fast-domain revision containing
   issue #165.
2. Keep the current "disable/unmount preview before delete" behavior.
3. Confirm delete succeeds immediately after preview in the normal case.
4. Confirm a persistent lock or permission failure still surfaces a useful
   `409` message and does not clear stale frontend state incorrectly.
5. Confirm `queued`, `processing`, and `manual` conflicts still show state-aware
   UI.

---

## Related files

- `fast-domain/src/fast_domain/assets/services/file_delete.py`
- `fast-domain/src/fast_domain/assets/services/youtube_download_service.py`
- `fast-domain/src/fast_domain/assets/services/asset_purge_service.py`
- `fast-domain/src/fast_domain/assets/api/routes.py`
- `fast-domain/docs/guides/assets/api_and_lifecycle.md`
- `fast-domain/docs/issues/completed/165_youtube_download_delete_file_lock_retry.md`
- `fast-domain/docs/issues/completed/124_youtube_e2e_windows_purge_file_lock.md`
- `fast-domain/docs/proposals/008_client_gui_youtube_download_delete.md`

---

## Discussion log

### 2026-05-30

- fast-domain issue #165 was implemented.
- Shared bounded file deletion retry was added for assets services.
- YouTube downloaded-media delete now retries transient file locks before
  returning `409`.
- `uv run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov`
  passed with `388 passed, 1 skipped`.
- `uv run e2e all` passed, including video and YouTube runtime E2E.
- This proposal was created to communicate the downstream rollout contract to
  `mine-py` and the frontend.

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
