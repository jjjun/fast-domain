---
origin: mine-py#0@046ae060
to: fast-domain
reply_to: 
created: 2026-06-27
title: Normalize URL image filenames before sync asset upload
---

# Proposal: Normalize URL image filenames before sync asset upload

Problem

SyncAssetIngestionService.create_or_link_image_from_url can fail for valid remote images when the URL path extension disagrees with the response Content-Type / actual image bytes. A production mine-py ani-bandai.crawl-detail task hit this stack:

- SyncAssetIngestionService._persist_new_image_asset
- file_upload_service.upload_file(bytes, filename=..., content_type=...)
- FileUploadService.validate_file_content
- InvalidMimeTypeError: MIME type 'image/jpeg' not allowed

The message is misleading in this case. image/jpeg is present in the default FileConfig.allowed_mime_types. The failure happens because _resolve_filename_from_response currently trusts the URL path suffix when it is in allowed_extensions. For example, a URL ending in keyvisual.png with Content-Type image/jpeg and JPEG bytes is passed to upload_file as filename=keyvisual.png, content_type=image/jpeg. FileUploadService then correctly compares the .png extension against the JPEG header and raises InvalidMimeTypeError("image/jpeg").

Minimal reproduction from mine-py current submodule:

```python
from fast_domain.files.service import FileUploadService

svc = FileUploadService()
jpeg = b"\xff\xd8\xff\xe0" + b"0" * 64
svc.validate_file_content(
    filename="keyvisual.png",
    content_type="image/jpeg",
    data=jpeg,
)
# InvalidMimeTypeError: MIME type 'image/jpeg' not allowed
```

Why this belongs in fast-domain

Consumer projects call SyncAssetIngestionService.create_or_link_image_from_url with domain source/group metadata only. URL download, filename resolution, image validation, and upload-file compatibility are generic fast-domain responsibilities. Project-side callers cannot reliably know the final response content type or bytes before the generic service downloads the file.

Proposed fix

Normalize the downloaded image filename to match the verified response/content image type before calling file_upload_service.upload_file.

One reasonable approach:

1. In SyncAssetIngestionService._read_image_bytes_from_response, after reading content, validate bytes with validate_image_bytes or equivalent header/Pillow detection.
2. Resolve the canonical extension from the detected image format or high-confidence content type.
3. Preserve the URL basename stem when useful, but replace an extension that conflicts with the detected format. For example keyvisual.png + JPEG bytes becomes keyvisual.jpg.
4. Keep rejecting non-image content types and unsupported image formats according to the existing asset/image policy.
5. Add a unit test where URL path is .png, response Content-Type is image/jpeg, and bytes are JPEG. The service should return a .jpg filename or otherwise upload successfully with matching metadata.
6. Consider improving the exception message or wrapping context so extension/header mismatches are distinguishable from allowed_mime_types allowlist failures.

Acceptance criteria

- create_or_link_image_from_url accepts a valid JPEG image even when the URL path ends with .png or .webp, as long as image policy allows JPEG.
- The final upload filename/content_type passed to FileUploadService are internally consistent.
- Existing security checks remain intact: non-image payloads, unsupported extensions/formats, oversized responses, unsafe URLs, and private-network redirects are still rejected.
- Regression tests cover URL-extension/content mismatch and do not weaken FileUploadService.validate_file_content for direct uploads.
