---
id: 165
status: completed
priority: medium
created: 2026-05-30
completed: 2026-05-30
title: YouTube download delete should retry transient file locks before 409
---


# Issue #165: YouTube download delete should retry transient file locks before 409

## Problem

`DELETE /assets/youtubes/{item_id}/download` can return `409 Conflict` and fail to
delete downloaded media when the file is still transiently locked on Windows, even
though no real state conflict exists. Waiting a short moment and retrying the same
request succeeds.

The root cause is on the fast-domain side, not the client. Downloaded media is
served by fast-domain itself through Starlette `FileResponse` directly from this
process:

- `GET /assets/{item_id}/download`
- `GET /assets/{item_id}/download/audio`
- `GET /assets/{item_id}/download/video`

(`serve_youtube_download*` in `src/fast_domain/assets/api/routes.py`)

Right after a preview/stream, the fast-domain process can still hold the file handle
(for example an unfinished Range request). When the delete endpoint then calls
`unlink()`, Windows refuses to remove the in-use file and raises `OSError`
(`WinError 32`).

Current behavior fails on the first lock:

`delete_youtube_download` (`routes.py`) calls `delete_youtube_download_files(youtube)`
and maps `YoutubeDownloadFileDeletionError` to `HTTPException(status_code=409)`.
`delete_youtube_download_files` -> `_delete_download_file`
(`src/fast_domain/assets/services/youtube_download_service.py`) calls `unlink()` and,
on the first `OSError`, immediately raises `YoutubeDownloadFileDeletionError` with no
retry. A single transient lock therefore surfaces as `409`.

This single-shot behavior was intentionally preserved. Issue #124
(`docs/issues/completed/124_youtube_e2e_windows_purge_file_lock.md`) added
retry/backoff only to `AssetPurgeService` physical deletion and explicitly kept the
active-lifecycle YouTube download delete API returning file locks as `409` without
resetting state. This issue updates that intentionally-preserved contract toward a
short bounded retry.

A client-side delay/retry alone is a weak workaround: the process holding the lock is
fast-domain itself, so a server-side bounded retry is more reliable and consistent
with the existing `AssetPurgeService` pattern. The mine-dashboard client also already
unmounts the player before deleting (`isMediaPreviewDisabled`), yet the proxy /
`FileResponse` handle release can still lag and leave a residual `409`.

## Proposed Solution

Apply the same bounded retry/backoff already proven in `AssetPurgeService` to the
YouTube download delete physical-deletion path.

1. Add bounded retry/backoff around `unlink()` in `_delete_download_file`
   (`youtube_download_service.py`), reusing the `AssetPurgeService._unlink_with_retry`
   logic:
   - `FileNotFoundError` keeps the current idempotent-success behavior
     (`_delete_download_file` currently returns `False`).
   - `OSError` retries with a short sleep between attempts.
   - Only after all attempts are exhausted does it raise
     `YoutubeDownloadFileDeletionError`, which still maps to `409`.
   - Default `attempts=6`, `delay=0.25s` (~1.5s total), matching `AssetPurgeService`.
2. Prefer extracting a single module-level helper (for example
   `unlink_with_retry(path, *, attempts, delay)`) shared by both
   `AssetPurgeService._unlink_with_retry` and `_delete_download_file`, so the retry
   policy lives in one place. If extraction is too invasive, duplicate the same
   small loop with identical defaults.
3. Do not change the state-based `409` guards in `delete_youtube_download`
   (`processing` / `queued` / `manual`). Retry stays scoped to the physical file
   layer, so the state-conflict `409` and the file-lock `409` remain distinguishable
   by message.
4. Optional: make the file-lock `409` machine-detectable by clients (for example a
   stable identifier in the detail, or an error code field) so the mine-dashboard
   side can reliably distinguish a lock `409` from a state-conflict `409`. Not
   required for this fix.

### Non-goals

- Asynchronous deletion or a new `delete_pending` state. A bounded retry is expected
  to absorb the common case at low cost.
- Changing `FileResponse` handle-release timing itself.
- Changing the `processing` / `queued` / `manual` `409` contract.

## Impact

- `src/fast_domain/assets/services/youtube_download_service.py`
  (`_delete_download_file`, `delete_youtube_download_files`,
  `YoutubeDownloadFileDeletionError`) - add bounded retry.
- `src/fast_domain/assets/services/asset_purge_service.py`
  (`_unlink_with_retry`) - source of the retry pattern; optionally refactored into a
  shared helper.
- `src/fast_domain/assets/api/routes.py`
  (`delete_youtube_download`) - unchanged contract; `409` only after retries are
  exhausted.
- Behavior: the common "delete right after preview" case stops surfacing a transient
  `409` to the user.

## Implementation Plan

1. Introduce a shared bounded `unlink_with_retry` helper (or duplicate the loop with
   identical defaults) and route `_delete_download_file` through it.
2. Keep `FileNotFoundError` as idempotent success and raise
   `YoutubeDownloadFileDeletionError` only after exhausting attempts.
3. Leave `delete_youtube_download` route state guards and the `409` mapping unchanged.
4. (Optional) Add a stable lock identifier / error code to the file-lock `409`.
5. Update assets docs if the delete contract description mentions immediate `409` on
   file lock.

## Test Plan

- Unit test: `_delete_download_file` retries on a simulated transient `OSError` and
  succeeds before the attempt budget is exhausted; raises
  `YoutubeDownloadFileDeletionError` only when all attempts fail; still treats
  `FileNotFoundError` as success.
- Existing assets unit/integration suites:
  `poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov`.
- Windows runtime YouTube E2E with download + delete to confirm the post-preview
  delete no longer returns a transient `409`:
  `poetry run e2e youtube`.

## Related Resources

- `docs/issues/completed/124_youtube_e2e_windows_purge_file_lock.md`
- `docs/issues/completed/109_youtube_downloaded_media_delete.md`
- `docs/proposals/008_client_gui_youtube_download_delete.md`
- `src/fast_domain/assets/services/youtube_download_service.py`
- `src/fast_domain/assets/services/asset_purge_service.py`
- `src/fast_domain/assets/api/routes.py`
- Originates from a mine-js-monorepo / mine-py proposal
  (mine-dashboard Video Studio "Delete downloaded media" 409 on Windows file lock);
  related client-side follow-up is tracked in mine-js-monorepo issue #183.

**Completed**: 2026-05-30

## Completion Notes

- Added shared bounded unlink retry and routed YouTube download file deletion through it while preserving 409 after exhausted retries.
- Verification: `uv run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov; uv run e2e all`
