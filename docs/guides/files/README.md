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

This endpoint is mounted only when `config.auth.enable` is true. It is included
directly by `create_app` (`fast_domain/__init__.py`) rather than through a
feature declaration, so it does not appear in `config.get_router_paths()`.

This endpoint is admin-only.

Expected behavior:

- unauthenticated: `401`
- authenticated non-admin user: `403`
- authenticated admin: `200`

Payload:

- `file`
- `group` (optional; defaults to `config.files.default_group`, which is
  `"general"`)

`group` must contain 1-64 ASCII letters, digits, underscores, hyphens, and dots;
a dot cannot be the first character. Separators, colons, whitespace, and Windows
reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1`-`COM9`, and `LPT1`-
`LPT9`, including names with extensions) are rejected. An omitted value uses
`config.files.default_group`; an explicit empty value is rejected. The resolved
upload directory must remain under its configured files or assets root.

Returned data includes the internal relative path for the uploaded general file.

Upload handling:

- files are written in chunks instead of being read fully into memory
- `config.files.max_file_size` is enforced during streaming
- partial files are deleted when the size limit is exceeded
- bytes-based internal uploads use the same filename extension and MIME allowlist
  validation as `UploadFile` uploads
- known binary formats are checked against high-confidence file headers; for
  example, a `.png` upload must start with a PNG header, and a `.pdf` upload must
  start with a PDF header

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

`config.files.upload_path` is the upload root. It defaults to
`<data_path>/uploads` when unset. `config.files.upload_file_path` and
`config.files.upload_asset_path` override the `files/` and `assets/` directories
independently; when one is set, that kind is stored under
`<override>/<group>/` instead of `<upload_root>/files|assets/<group>/`.

Stored paths are resolved under the configured upload root. Relative paths that
traverse outside that root are rejected. Absolute paths are accepted only when
they still resolve inside the upload root; this keeps internal cleanup paths
working while preventing deletes outside upload storage.

The rule itself is `fast_domain.files.paths.resolve_within_root()`: it resolves
a path and raises `ValueError` unless the result is the given root or lies below
it. `FileConfig.resolve_storage_path()` and the asset helpers that overwrite or
purge a stored file call it. The function neither resolves the root nor joins:
each caller passes a root it has already resolved and the full path to check.

The stored path returned by an upload (`relative_path`) is computed against the
resolved upload root, so a `data_path` or `upload_path` that contains a symlink
yields the same `files|assets/<group>/<name>` value as a plain directory. A
`files.upload_file_path` or `files.upload_asset_path` override that places a kind
outside the upload root is rejected at upload time with `ValueError`
("stored path resolves outside upload root", `400` from `POST /files/upload`),
before any bytes are written, because `resolve_storage_path()` could not serve
such a file.

## Size Limits

Generic uploads use:

- `config.files.max_file_size` (default 50 MiB)
- `config.files.max_request_body_bytes` (default: `max_file_size` plus 1 MiB)
- `config.files.max_json_body_bytes` (default 2 MiB)
- `config.files.max_urlencoded_body_bytes` (default 256 KiB)
- `config.files.allowed_extensions`
- `config.files.allowed_mime_types`

`create_app()` installs an ASGI request-body limit middleware for every HTTP
route. It counts received body bytes before FastAPI parses multipart, JSON, or
other request bodies, and returns `413` with the plain text
`Request body too large` as soon as the configured limit is exceeded. Multipart
boundaries and form fields count toward the total, as do all files in a request.
The per-file `max_file_size` check remains in place as a second check after
parsing.

### Overall cap

Set `config.files.max_request_body_bytes` to a positive integer for an explicit
total request-body cap. `None` uses `config.files.max_file_size + 1 MiB`, which
allows room for ordinary multipart framing around a single maximum-sized file.
Set it to `0` to disable the overall cap; negative values are invalid. A reverse
proxy or ingress body-size cap is still recommended so oversized requests can be
rejected before reaching the Python worker.

### JSON and urlencoded caps

FastAPI parses a request body before it runs the dependencies of a route, and
authentication and rate limits are dependencies. JSON and urlencoded bodies
therefore have lower caps than uploads:

| Request `Content-Type` | Setting | Default |
|---|---|---|
| `application/json`, `application/*+json`, or none | `config.files.max_json_body_bytes` | 2 MiB |
| `application/x-www-form-urlencoded` | `config.files.max_urlencoded_body_bytes` | 256 KiB |
| anything else, such as `multipart/form-data` or a raw upload | only the overall cap | |

- The content type is matched the way FastAPI and Starlette match it: the first
  `Content-Type` header counts, and letter case and parameters such as `charset`
  do not matter. A client that uploads raw bytes must send a content type,
  because a request without one gets the JSON cap.
- These caps are checked when the body is read. A larger declared
  `Content-Length` is rejected before any byte is read, and a body without a
  declared length is rejected once it exceeds the cap. A route that answers
  without reading its body is not affected.
- They never loosen the overall cap. Each setting is independent: `0` disables
  that cap only, and the JSON and urlencoded caps still apply when
  `max_request_body_bytes` is `0`. Negative values are invalid.

Limitation: a `multipart/form-data` body sent to a route without its own cap,
such as the upload route `POST /files/upload`, is still received and parsed up to
the overall cap before the caller is authenticated. Keep the reverse proxy or
ingress cap in place for these routes.

### Route caps

To give a router its own cap, configure its route class with
`body_limited_route_class(max_body_bytes)`:

```python
from fastapi import APIRouter

from fast_domain.request_body_limit import body_limited_route_class

router = APIRouter(route_class=body_limited_route_class(8 * 1024 * 1024))
```

For a single route, pass the same factory result as `route_class_override` to
`router.add_api_route()`. The factory configures `BodyLimitedAPIRoute`, which
rejects declared or received bodies over the route cap with `413`. When an
effective overall cap is enabled, a route cap must not exceed it. If the overall
cap is disabled, the route cap still applies; per-route limits can tighten the
overall cap but cannot loosen or disable it.

A route cap replaces the JSON and urlencoded caps for its routes, in both
directions: it may be higher or lower than they are, and it applies to every
content type. A project with a route that accepts JSON above
`max_json_body_bytes` declares a route cap for that route, as in the example
above, and leaves the setting unchanged for all other routes. Raise
`max_json_body_bytes` itself only when a body is read outside an `APIRoute`, for
example by a mounted ASGI app or by a middleware. Such code cannot declare a
route cap.

The auth routes that read a body declare a cap of 64 KiB, or the overall cap when
that is lower.

### Content validation

Content validation uses lightweight header sniffing for common binary formats:

- images: JPEG, PNG, GIF, WebP, AVIF
- video: MP4, MOV, WebM, AVI
- audio: MP3, WAV, Ogg
- documents: PDF

Text and Markdown files do not have stable magic bytes, but uploads containing
NUL bytes are rejected as binary content.

Image-specific validation also uses `config.assets.image_max_pixels` when assets
or image-derived files need Pillow validation.

## Related Guides

- [Assets Guide](../assets/README.md)
- [Auth Guide](../auth/README.md)
- [Config Hook Guide](../config_hook.md)
