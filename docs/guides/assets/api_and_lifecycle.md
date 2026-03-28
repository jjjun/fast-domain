# Assets API And Lifecycle

このページは、`src/fast_domain/assets/api/asset_routes.py` と関連 service が提供している
現在の API 契約と lifecycle をまとめたものです。

## API 一覧

base prefix:

```text
/assets
```

asset item endpoint:

- `GET /assets/items`
- `GET /assets/items/{item_id}`
- `PUT /assets/items/{item_id}`
- `PATCH /assets/items/{item_id}`
- `DELETE /assets/items/{item_id}`
- `POST /assets/items/{item_id}/restore`

create endpoint:

- `POST /assets/audios`
- `POST /assets/videos`
- `POST /assets/images`
- `POST /assets/youtubes`
- `POST /assets/links`

tag endpoint:

- `GET /assets/tags`
- `GET /assets/tags/{tag_id}`
- `POST /assets/tags`
- `PUT /assets/tags/{tag_id}`
- `PATCH /assets/tags/{tag_id}`
- `DELETE /assets/tags/{tag_id}`
- `POST /assets/items/{item_id}/tags`
- `DELETE /assets/items/{item_id}/tags/{tag_id}`

## create フロー

すべての create endpoint は `AssetCreateService` から `StrategyFactory` 経由で
asset type ごとの strategy を呼びます。

大まかな流れ:

1. request payload を parse する
2. canonical identity を作る
3. active / deleted 両方を含めて duplicate identity を検査する
4. create payload を validation する
5. file-backed asset は `upload_kind="asset"` と `group` で保存先を解決する
6. `AssetItemModel` を作成する
7. detail row を作成する
8. audio / video は `verification_status = "pending"` で作成する
9. commit 後に response を serialize する
10. audio / video は ARQ 有効時に `verify_asset_job` を enqueue する

file-backed asset の保存先:

- 実ファイル: `uploads/assets/<group>/...`
- DB `storage_path`: `assets/<group>/...`

## asset type ごとの create 契約

### Audio

- request type: `multipart/form-data`
- 必須: `file`
- 任意: `group`, `title`, `duration_ms`, `note`, `meta`
- identity: SHA-256 content hash
- title 未指定時は filename stem から fallback
- verification:
  - create 時点の metadata は provisional
  - response は `verification_status = "pending"`

### Video

- request type: `multipart/form-data`
- 必須: `file`
- 任意: `group`, `title`, `width`, `height`, `fps`, `duration_ms`, `codec`, `note`, `meta`
- identity: SHA-256 content hash
- file extension は `.mp4` のみ許可
- title 未指定時は filename stem から fallback
- verification:
  - create 時点の metadata は provisional
  - response は `verification_status = "pending"`

### Image

- request type: `multipart/form-data`
- 必須: `file`
- 任意: `group`, `title`, `width`, `height`, `note`, `meta`
- identity: SHA-256 content hash
- title 未指定時は filename stem から fallback
- `width == 0` または `height == 0` の場合は server が画像を読んで両方の寸法を確定する
- verification status は `not_required`

### YouTube

- request type: JSON
- 必須: `youtube_url`
- 任意: `title`, `note`, `meta`
- identity: `video_id`
- file-backed ではないので `storage_path` は空文字

### Link

- request type: JSON
- 必須: `url`
- 任意: `title`, `link_type`, `site_name`, `description`, `note`, `meta`
- identity: `normalized_url`
- file-backed ではないので `storage_path` は空文字

## update 契約

`PATCH` / `PUT /assets/items/{item_id}` で更新できるのは共通フィールドだけです。

現在更新可能な項目:

- `title`
- `note`

detail field は generic update API では更新できません。

## list 契約

`GET /assets/items` は default で active asset のみ返します。

現在の list mode:

- default: active assets only
- `deleted_only=true`: soft-deleted assets only

generic な `include_deleted` mode はありません。

response には `deleted_at` が含まれます。

## verification lifecycle

audio / video では technical metadata を server 側で検証します。

流れ:

1. create 時に client 提供 metadata を一旦保存する
2. background verification が保存済みファイルから server-side metadata を計算する
3. 差分があれば detail row を server-side の値で更新する
4. 結果を `asset_item_verification_logs` に記録する

status:

- `not_required`
- `pending`
- `verified`
- `mismatch`
- `verification_failed`

verification 対象 file の解決には、保存済みの `assets/<group>/...` path を使います。

## delete / restore / purge

### Soft Delete

`DELETE /assets/items/{item_id}` は soft delete です。

流れ:

1. active asset を取得する
2. deleted 状態にする
3. 必要なら `soft_delete_relation_cleanup` を呼ぶ
4. commit する

影響:

- row は DB に残る
- duplicate identity 判定では引き続き見える
- 所有ファイルはこの時点では削除しない

### Restore

`POST /assets/items/{item_id}/restore` は soft-deleted asset を restore します。

流れ:

1. deleted row を含めて asset を取得する
2. active asset だった場合は reject する
3. `deleted_at` を clear する
4. commit する

### Purge

purge は HTTP API ではなく `AssetPurgeService` と `purge_assets` task が担当します。

流れ:

1. retention cutoff より古い soft-deleted asset を探す
2. 必要なら `purge_relation_cleanup` を呼ぶ
3. file-backed asset の所有ファイルを削除する
4. asset row を hard delete する

所有ファイル削除の対象:

- `audio`
- `video`
- `voice`
- `image`

## request 例

image:

```bash
curl -X POST http://localhost:8110/assets/images \
  -F "file=@cover.png" \
  -F "group=anime" \
  -F "title=Cover" \
  -F "width=0" \
  -F "height=0" \
  -F "meta={\"role\":\"cover\"}"
```

audio:

```bash
curl -X POST http://localhost:8110/assets/audios \
  -F "file=@pv.mp3" \
  -F "group=anime" \
  -F "title=PV Audio"
```

## 現在の制約

- `voice` 用の generic HTTP create endpoint はない
- purge は task / service 経由で、HTTP endpoint はない
- restore は generic asset の deleted state だけを戻す
- project 側 relation の復元までは generic core では保証しない

Last updated: 2026-03-28
