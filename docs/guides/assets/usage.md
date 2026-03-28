# Assets 利用ガイド

このページでは、consumer project から `fast_domain.assets` を有効化して利用する方法を説明します。

## この機能を使う場面

`fast_domain.assets` は、次のような汎用 asset ストアが必要な場合に使います。

- `audio`, `video`, `image`, `youtube`, `link` の型付き asset レコード
- 論理削除と後続 purge
- canonical identity による重複防止
- 再利用可能な tag
- consumer project 側から hook で注入する relation cleanup

一方で、`thumbnail`, `pv` のような project 固有の意味付けや独自 join table は generic core ではなく consumer project 側で扱ってください。

## 機能の有効化

この機能はデフォルトでは無効です。consumer project の config hook で有効化します。

```python
from dataclasses import dataclass


def hook_config(config: dataclass) -> dataclass:
    config.assets.enable = True
    config.assets.purge_retention_days = 7
    return config
```

設定項目の詳細は [configuration.md](./configuration.md) を参照してください。

## 有効化されるもの

assets は default では無効です。`config.assets.enable = True` のとき、次が有効になります。

- `config.assets.router_path` を通じた `/assets` ルート
- `config.assets.model_location` を通じた asset model
- `config.assets.task_packages` を通じた asset task

audio / video の検証も設定可能です。

- create endpoint 自体は軽量なまま返す
- built-in verifier は `ffprobe` を使う
- project 側で `audio_metadata_verifier`, `video_metadata_verifier` に差し替えられる

## 対応している create フロー

現在の generic create endpoint:

- `POST /assets/audios`
- `POST /assets/videos`
- `POST /assets/images`
- `POST /assets/youtubes`
- `POST /assets/links`

現在の generic update / read / delete endpoint:

- `GET /assets/items`
- `GET /assets/items/{item_id}`
- `PATCH /assets/items/{item_id}`
- `PUT /assets/items/{item_id}`
- `DELETE /assets/items/{item_id}`
- `POST /assets/items/{item_id}/restore`

tag 用 endpoint も `/assets/tags` と `/assets/items/{item_id}/tags` 配下にあります。

## 最小利用例

link asset を作成:

```bash
curl -X POST http://localhost:8110/assets/links \
  -H "Content-Type: application/json" \
  -d "{\"url\":\"https://example.com/official\"}"
```

YouTube asset を作成:

```bash
curl -X POST http://localhost:8110/assets/youtubes \
  -H "Content-Type: application/json" \
  -d "{\"youtube_url\":\"https://www.youtube.com/watch?v=dQw4w9WgXcQ\"}"
```

image asset を作成:

```bash
curl -X POST http://localhost:8110/assets/images \
  -F "file=@cover.png" \
  -F "group=anime" \
  -F "title=Cover" \
  -F "width=0" \
  -F "height=0"
```

共通 `anime` group に audio asset を作成:

```bash
curl -X POST http://localhost:8110/assets/audios \
  -F "file=@pv.mp3" \
  -F "group=anime" \
  -F "title=PV Audio"
```

file-backed create endpoint (`/assets/audios`, `/assets/videos`, `/assets/images`) では:

- `file` は必須
- `group` は任意で、未指定時は `general`
- `title` は任意
- `title` を省略すると、upload された filename から fallback title を作る
- 保存先は `uploads/assets/<group>/...`
- file-backed asset の `storage_path` は `assets/<group>/...` 形式で保存される

audio / video asset の response には検証状態も含まれます。

- 新規 upload は `verification_status = "pending"` で始まる
- 後続の verification で `verified`, `mismatch`, `verification_failed` に更新される

`meta` の扱い:

- JSON create endpoint では `meta` は object
- multipart create endpoint では `meta` は JSON object 文字列

multipart の `meta` が JSON object 文字列でない場合、API は `400` を返します。

## Identity ルール

重複防止は title ベースではなく identity ベースです。

- file-backed asset: `content_hash`
- `youtube`: `video_id`
- `link`: `normalized_url`

そのため、次の挙動になります。

- title の重複は許可される
- identity の重複は拒否される
- 論理削除済み row も identity を占有し続ける
- 同じ identity を再利用できるのは purge 後だけ

## ファイル保存レイアウト

現在の upload レイアウトでは、通常 file upload と asset 管理ファイルを分離しています。

物理レイアウト:

```text
<upload_root>/
  files/
    <group>/
  assets/
    <group>/
```

例:

- 通常 file upload で `group=anime` -> `uploads/files/anime/...`
- image asset で `group=anime` -> `uploads/assets/anime/...`
- image asset で group 未指定 -> `uploads/assets/general/...`

保存される相対 path:

- 通常 file upload: `files/<group>/...`
- file-backed asset: `assets/<group>/...`

この形にしているのは、保存 path を見ただけで asset 管理対象かどうかを識別できるようにするためです。

## Delete / Restore / Purge

`DELETE /assets/items/{id}` は常に論理削除です。

この操作では:

- row を deleted 状態にする
- DB row 自体は残す
- 所有ファイルは削除しない

物理削除は purge で行います。

- `AssetPurgeService`
- `fast_domain.assets.tasks.assets.purge_assets`

restore は次で行います。

- `POST /assets/items/{id}/restore`
- `fast_domain.assets.tasks.assets.restore_assets`

metadata verification は次で行います。

- `fast_domain.assets.tasks.assets.verify_assets`
- `fast_domain.assets.tasks.arq_worker.verify_asset_job`

## consumer project 側の責務

consumer project 側で持つべきもの:

- project 固有 relation table
- relation cleanup 実装
- project 固有 role semantics
- asset 利用時の認可
- asset から業務 entity を組み立てる workflow

generic core 側で持つもの:

- asset row lifecycle
- 重複防止
- generic tag 操作
- 所有ファイルの purge
- `uploads/assets/<group>/...` 配下での asset ファイル path 解決

## 関連ページ

- [README.md](./README.md)
- [configuration.md](./configuration.md)
- [api_and_lifecycle.md](./api_and_lifecycle.md)

## task / worker からの image ingestion

HTTP API を通さず sync task / worker / CLI から image asset を取り込みたい場合は
`SyncAssetIngestionService` を使う。

```python
from repom.database import get_reusable_sync_transaction

from fast_domain.assets.services import SyncAssetIngestionService


with get_reusable_sync_transaction() as session:
    service = SyncAssetIngestionService(session=session)
    asset = service.create_or_link_image_from_bytes(
        content=image_bytes,
        filename="cover.png",
        group="anime",
        metadata={
            "source_domain": "ani_dani",
            "source_kind": "detail_key_visual",
            "source_ref_id": 123,
            "ingested_by": "task:ani-dani.sync-assets",
        },
    )
```

URL 起点の場合:

```python
with get_reusable_sync_transaction() as session:
    service = SyncAssetIngestionService(session=session)
    asset = service.create_or_link_image_from_url(
        url="https://example.com/cover.png",
        group="anime",
        metadata={"source_domain": "ani_dani"},
    )
```

この service の現在の挙動:

- active duplicate は既存 asset を再利用する
- soft-deleted duplicate は restore せずエラーにする
- URL ingestion では timeout / retry / redirect / size / content-type を検証する
- 新規作成時は `uploads/assets/<group>/...` に保存する
- DB 永続化失敗時は best-effort で orphan file を削除する
