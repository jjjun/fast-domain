---
id: 180
status: completed
priority: medium
created: 2026-06-27
completed: 2026-06-27
stage: done
origin: mine-py#0@046ae060
title: Normalize URL image filenames before sync asset upload
---

# Issue #180: Normalize URL image filenames before sync asset upload

## Problem

`SyncAssetIngestionService.create_or_link_image_from_url()` can fail for valid
remote images when the URL path extension disagrees with the response
`Content-Type` and actual image bytes.

Example: a URL ending in `keyvisual.png` may return `Content-Type: image/jpeg`
with JPEG bytes. The current filename resolution trusts the `.png` URL suffix
because it is an allowed extension, so the service later calls
`file_upload_service.upload_file()` with `filename="keyvisual.png"` and
`content_type="image/jpeg"`. `FileUploadService.validate_file_content()` then
correctly rejects the `.png` filename against the JPEG header and raises
`InvalidMimeTypeError("image/jpeg")`.

The direct upload validation should remain strict. The bug is that URL image
ingestion passes internally inconsistent file metadata to the upload service
after it has already downloaded enough data to identify the image.

## Proposed Solution

Normalize downloaded URL image metadata before upload:

- read the response bytes before final filename normalization
- validate the bytes with `validate_image_bytes()` or equivalent image detection
- map the detected image format to the canonical extension and MIME type
- preserve the URL basename stem where useful, but replace a conflicting suffix
  with the detected format suffix
- keep rejecting non-image content types, unsupported image formats, empty
  payloads, oversized payloads, unsafe URLs, private-network redirects, and
  disallowed extensions

Do not weaken `FileUploadService.validate_file_content()` for direct uploads.

## Impact

- `src/fast_domain/assets/services/sync_asset_ingestion_service.py`
- `tests/unit_tests/assets/test_sync_asset_ingestion_service.py`
- Possibly `tests/unit_tests/assets/test_image_validation.py` if a shared format
  mapping helper is introduced

Affected behavior: `create_or_link_image_from_url()` should accept valid JPEG
images even when the source URL ends with `.png` or `.webp`, as long as JPEG is
allowed by the existing image and file policies. The final filename and
content_type passed to the upload service must be internally consistent.

## Implementation Plan

1. Add a failing unit test for a downloaded response whose URL path ends in
   `.png`, response `Content-Type` is `image/jpeg`, and bytes are JPEG.
2. Update `SyncAssetIngestionService._read_image_bytes_from_response()` so it
   reads content before final filename normalization and validates the image
   bytes.
3. Add or reuse a small mapping from detected image formats to canonical
   extension and MIME type, covering at least JPEG, PNG, GIF, and WEBP.
4. Preserve useful URL filename stems while replacing mismatched suffixes, e.g.
   `keyvisual.png` becomes `keyvisual.jpg` for JPEG bytes.
5. Keep metadata validation for response `Content-Type` so non-image responses
   remain rejected before upload.
6. Ensure unsupported image formats still fail through the existing file/image
   policy instead of being uploaded with a generic extension.
7. Keep direct `FileUploadService` behavior unchanged.

## Test Plan

- `uv run pytest tests/unit_tests/assets/test_sync_asset_ingestion_service.py tests/unit_tests/test_file_upload_service.py --no-cov`
- `uv run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov`
- `uv run issuekit check-encoding`
- `issuekit validate`

Runtime E2E is not required for this narrow URL filename normalization unless
the implementation touches broader file-backed upload storage, media delivery,
purge, YouTube downloads, ffprobe, or runtime task behavior.

## Related Resources

- `docs/issues/incoming/adopted/mine_py__0__normalize_url_image_filenames_before_sync_asset_upload.md`
- `docs/guides/assets/README.md`
- `docs/guides/testing/assets_testing.md`
- `src/fast_domain/assets/services/sync_asset_ingestion_service.py`
- `src/fast_domain/files/service.py`

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-27

## Completion Notes

- Approved by codex.
- Verification: `Reviewed diff and reran: uv run pytest tests/unit_tests/assets/test_sync_asset_ingestion_service.py tests/unit_tests/assets/test_image_validation.py tests/unit_tests/test_file_upload_service.py --no-cov; uv run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov; uv run ruff check targeted files; uv run issuekit check-encoding; issuekit validate. URL image ingestion now normalizes filename/content_type from detected bytes and direct FileUploadService validation remains strict.`
