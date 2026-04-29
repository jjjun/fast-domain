# Assets Usage

This page describes how consumer projects should use `fast_domain.assets` as it exists today.

## Enable The Feature

Example:

```python
def hook_config(config):
    config.assets.enable = True
    return config
```

## Use The Admin API For Management

The generic `/assets` API is admin-only.

Use it for:

- creating assets
- listing assets
- updating title, note, and visibility
- deleting and restoring assets
- managing tags

## Use `content_url` For Media Rendering

For file-backed assets, clients should render media from `content_url`.

Examples:

- image: `<img src={item.content_url}>`
- audio: `<audio src={item.content_url} controls>`
- video: `<video src={item.content_url} controls>`

Do not build URLs from `storage_path`.
`storage_path` is no longer part of the API response contract.

## Visibility Model

Each asset has a `visibility` value.

Current values:

- `public`
- `authenticated`
- `admin`

Default:

- `authenticated`

Suggested usage:

- public promotional images or videos
  - `public`
- logged-in user content
  - `authenticated`
- operational or backoffice-only media
  - `admin`

## Auth Model For Browsers

The recommended client model is cookie-based media delivery.

Expected flow:

1. login through `/auth/login`
2. backend sets auth cookie
3. admin UI reads asset metadata from `/assets/*`
4. UI renders `content_url`
5. browser requests `/media/assets/{id}` with the cookie

This works naturally with `<img>`, `<audio>`, and `<video>`.

## File-Backed Asset Create Parameters

Multipart endpoints:

- `POST /assets/audios`
- `POST /assets/videos`
- `POST /assets/images`

Common fields:

- `file`
- `group`
- `title`
- `note`
- `meta`
- `visibility`

Type-specific fields still apply.

## JSON Asset Create Parameters

JSON endpoints:

- `POST /assets/youtubes`
- `POST /assets/links`

These also accept `visibility`, even though they are not served by `/media/assets/{id}`.

This keeps a consistent asset policy model across asset types.

`POST /assets/youtubes` also accepts:

- `download_requested`
- `download_mode`: `normal`, `audio_only`, `video_only`, or `split_av`

Use `PATCH /assets/youtubes/{id}/download` to change those settings after create.

## Delivery Endpoint

Canonical media delivery endpoint:

```text
GET /media/assets/{id}
```

This endpoint:

- resolves the asset by id
- checks `visibility`
- serves file-backed media only

YouTube assets with downloaded files use dedicated delivery endpoints:

- `GET /media/assets/{id}/download`
- `GET /media/assets/{id}/download/audio`
- `GET /media/assets/{id}/download/video`

The old direct file delivery endpoint is gone:

- `GET /files/{path}` removed

## Internal Storage

Internal storage still uses `storage_path` in the database and on the server.

Example internal values:

- `assets/general/cover.png`
- `assets/anime/pv.mp4`

That internal detail should remain server-side.
