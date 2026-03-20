# Assets API とライフサイクル

このページでは、`src/fast_domain/assets/api/asset_routes.py` と関連 service に基づく現行挙動を整理します。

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

型別 create endpoint:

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

すべての create endpoint は `AssetCreateService` を通り、`StrategyFactory` が選ぶ strategy に処理を委譲します。

高レベルの流れ:

1. request payload を parse する
2. canonical identity を構築する
3. 論理削除済み row を含めて duplicate identity を拒否する
4. 型固有の入力を検証する
5. file-backed asset の場合は `upload_kind="asset"` と `group` から保存先を解決する
6. `AssetItemModel` を作る
7. 型固有 detail row を作る
8. audio / video では `verification_status = "pending"` で初期化する
9. commit して serialize した response を返す
10. audio / video では Arq 有効時に `verify_asset_job` を enqueue する

file-backed asset では、strategy 自体は物理パスを組み立てません。保存先は中央 resolver によって決まり、`storage_path` には `assets/<group>/...` が保存されます。

## 型別 create 挙動

### Audio

- request type: `multipart/form-data`
- 必須: `file`
- 任意: `group`, `title`, `duration_ms`, `note`, `meta`
- identity: SHA-256 content hash
- `title` を省略すると filename から fallback title を作る
- 保存挙動:
  - `group` の default は `general`
  - 保存先は `uploads/assets/<group>/...`
  - `storage_path` は `assets/<group>/...`
- verification:
  - create 時点の metadata は provisional
  - response は `verification_status = "pending"` で始まる

### Video

- request type: `multipart/form-data`
- 必須: `file`
- 任意: `group`, `title`, `width`, `height`, `fps`, `duration_ms`, `codec`, `note`, `meta`
- identity: SHA-256 content hash
- 現在は `.mp4` のみ受け付ける
- `title` を省略すると filename から fallback title を作る
- 保存挙動:
  - `group` の default は `general`
  - 保存先は `uploads/assets/<group>/...`
  - `storage_path` は `assets/<group>/...`
- verification:
  - create 時点の metadata は provisional
  - response は `verification_status = "pending"` で始まる

### Image

- request type: `multipart/form-data`
- 必須: `file`
- 任意: `group`, `title`, `width`, `height`, `note`, `meta`
- identity: SHA-256 content hash
- `title` を省略すると filename から fallback title を作る
- `width == 0` または `height == 0` の場合は画像から自動検出する
- 保存挙動:
  - `group` の default は `general`
  - 保存先は `uploads/assets/<group>/...`
  - `storage_path` は `assets/<group>/...`
- verification:
  - generic image asset は現状 `not_required`

### YouTube

- request type: JSON
- 必須: `youtube_url`
- 任意: `title`, `note`, `meta`
- identity: 抽出した `video_id`
- file-backed ではないため `storage_path` は空

### Link

- request type: JSON
- 必須: `url`
- 任意: `title`, `link_type`, `site_name`, `description`, `note`, `meta`
- identity: `normalized_url`
- file-backed ではないため `storage_path` は空

## update 挙動

`PATCH` / `PUT /assets/items/{item_id}` では、共通項目のみ更新できます。

現在更新可能なのは:

- `title`
- `note`

型固有の detail field は generic update API では受け付けません。

## verification ライフサイクル

audio / video は二段階 metadata モデルを使います。

1. create では client 提供 metadata を一旦受け取る
2. background verification が保存済みファイルから server-side metadata を計算する
3. 差分があれば detail row を server-side 値で上書きする
4. 各 verification 試行は `asset_item_verification_logs` に監査ログを書き込む

status 値:

- `not_required`
- `pending`
- `verified`
- `mismatch`
- `verification_failed`

verification 時の file 解決は、保存された `assets/<group>/...` path を使います。

## delete / restore / purge

### Soft Delete

`DELETE /assets/items/{item_id}` は論理削除です。

現在の挙動:

1. asset を読む
2. deleted 状態にする
3. 必要なら `soft_delete_relation_cleanup` を呼ぶ
4. commit する

影響:

- row は DB に残る
- duplicate identity 判定からも見え続ける
- 所有ファイルはこの時点では消さない

### Restore

`POST /assets/items/{item_id}/restore` は論理削除済み asset を restore します。

現在の挙動:

1. deleted row を含めて asset を読む
2. active な asset なら reject
3. `deleted_at` をクリアする
4. commit する

### Purge

purge は HTTP API ではなく `AssetPurgeService` と `purge_assets` task が担当します。

現在の挙動:

1. retention cutoff より古い soft-deleted asset を探す
2. 必要なら `purge_relation_cleanup` を呼ぶ
3. file-backed asset の所有ファイルがあれば削除する
4. asset row を hard delete する

ファイル削除対象:

- `audio`
- `video`
- `voice`
- `image`

file-backed asset の purge では、保存された `assets/<group>/...` path から物理ファイルを解決します。

## request 例

image を作成:

```bash
curl -X POST http://localhost:8110/assets/images \
  -F "file=@cover.png" \
  -F "group=anime" \
  -F "title=Cover" \
  -F "width=0" \
  -F "height=0" \
  -F "meta={\"role\":\"cover\"}"
```

audio を作成:

```bash
curl -X POST http://localhost:8110/assets/audios \
  -F "file=@pv.mp3" \
  -F "group=anime" \
  -F "title=PV Audio"
```

## 現在のギャップ

- `voice` 用の generic HTTP create endpoint はまだない
- purge は task / service 経由で、HTTP endpoint はない
- restore は soft delete hook で外された project 側 relation を再構築しない
