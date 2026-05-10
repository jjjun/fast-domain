# Files Guide

`fast_domain.files` owns generic file upload storage and path resolution.

## What This Feature Owns

- upload path resolution
- upload validation
- generic file upload service
- `POST /files/upload`

## What This Feature Does Not Own

- browser media delivery for assets
- asset-level visibility policy
- direct public serving of uploaded paths

Asset delivery is now owned by the assets media endpoint:

- `GET /media/assets/{id}`

## Current API

### `POST /files/upload`

This endpoint is admin-only.

Expected behavior:

- unauthenticated: `401`
- authenticated non-admin user: `403`
- authenticated admin: `200`

Payload:

- `file`
- `group`

Returned data includes the internal relative path for the uploaded general file.

Upload handling:

- files are written in chunks instead of being read fully into memory
- `config.files.max_file_size` is enforced during streaming
- partial files are deleted when the size limit is exceeded
- bytes-based internal uploads use the same filename extension and MIME allowlist
  validation as `UploadFile` uploads

## Removed API

The old direct file delivery endpoint has been removed:

- `GET /files/{path}`

Reasons:

- it bypassed asset-aware visibility checks
- it encouraged clients to depend on internal storage paths
- media rendering should go through the canonical asset delivery endpoint

## Storage Layout

General files are stored under:

```text
<upload_root>/
  files/
    <group>/
```

Asset uploads are stored separately under:

```text
<upload_root>/
  assets/
    <group>/
```

Stored paths are resolved under the configured upload root. Relative paths that
traverse outside that root are rejected. Absolute paths are accepted only when
they still resolve inside the upload root; this keeps internal cleanup paths
working while preventing deletes outside upload storage.

## Size Limits

Generic uploads use:

- `config.files.max_file_size`
- `config.files.allowed_extensions`
- `config.files.allowed_mime_types`

Image-specific validation also uses `config.assets.image_max_pixels` when assets
or image-derived files need Pillow validation.

## Related Guides

- [Assets Guide](../assets/README.md)
- [Auth Guide](../auth/README.md)
- [Config Hook Guide](../config_hook.md)
