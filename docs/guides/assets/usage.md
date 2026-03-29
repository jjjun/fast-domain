# Assets Usage

このページは、consumer project から `fast_domain.assets` を有効化して使うための実務ガイドです。
実装事実の一覧は [README.md](./README.md) を先に確認してください。

## この feature を使う場面

`fast_domain.assets` は、汎用 asset ストアが必要な場合に使います。

現在の generic core が扱うもの:

- `audio`
- `video`
- `image`
- `youtube`
- `link`
- soft delete / restore / purge
- canonical identity による重複防止
- tag
- consumer project 側 hook による relation cleanup

generic core が扱わないもの:

- `thumbnail` や `pv` のような project 固有 role
- project 固有 join table
- project 固有の relation 意味付け
- project 側 workflow

## 有効化の基本

assets は config object 上では default で無効です。
consumer project 側の `config_hook` で有効化してください。

```python
from dataclasses import dataclass


def hook_config(config: dataclass) -> dataclass:
    config.assets.enable = True
    config.assets.purge_retention_days = 7
    return config
```

詳しい設定項目は [configuration.md](./configuration.md) を参照してください。

## 有効化すると増えるもの

`config.assets.enable = True` のとき、最終的な設定解決では次が有効になります。

- `config.assets.router_path`
  - `/assets` API を提供する router
- `config.assets.model_location`
  - asset model 群
- `config.assets.task_packages`
  - purge / restore / verify の invoke task

audio / video の verification については、次のどちらかを使います。

- built-in verifier
  - `ffprobe` を使用
- project 側 callback
  - `audio_metadata_verifier`
  - `video_metadata_verifier`

## 現在の create エンドポイント

generic create endpoint:

- `POST /assets/audios`
- `POST /assets/videos`
- `POST /assets/images`
- `POST /assets/youtubes`
- `POST /assets/links`

generic update / read / delete endpoint:

- `GET /assets/items`
- `GET /assets/items/{item_id}`
- `PATCH /assets/items/{item_id}`
- `PUT /assets/items/{item_id}`
- `DELETE /assets/items/{item_id}`
- `POST /assets/items/{item_id}/restore`

tag endpoint:

- `/assets/tags`
- `/assets/items/{item_id}/tags`

## 最小利用例

link asset:

```bash
curl -X POST http://localhost:8110/assets/links \
  -H "Content-Type: application/json" \
  -d "{\"url\":\"https://example.com/official\"}"
```

YouTube asset:

```bash
curl -X POST http://localhost:8110/assets/youtubes \
  -H "Content-Type: application/json" \
  -d "{\"youtube_url\":\"https://www.youtube.com/watch?v=dQw4w9WgXcQ\"}"
```

image asset:

```bash
curl -X POST http://localhost:8110/assets/images \
  -F "file=@cover.png" \
  -F "group=anime" \
  -F "title=Cover" \
  -F "width=0" \
  -F "height=0"
```

audio asset:

```bash
curl -X POST http://localhost:8110/assets/audios \
  -F "file=@pv.mp3" \
  -F "group=anime" \
  -F "title=PV Audio"
```

## file-backed asset の基本ルール

対象:

- `/assets/audios`
- `/assets/videos`
- `/assets/images`

共通ルール:

- `file` は必須
- `group` は省略可能で default は `general`
- `title` は省略可能
- title 未指定時は filename から fallback title を作る
- 保存先は `uploads/assets/<group>/...`
- DB の `storage_path` には `assets/<group>/...` が入る

audio / video は作成直後の technical metadata が暫定値です。

- create 時点では `verification_status = "pending"`
- 後続 verification で `verified` / `mismatch` / `verification_failed` に更新される

`meta` の扱い:

- JSON create endpoint では object
- multipart create endpoint では JSON object string
- multipart の `meta` が object string でない場合は `400`

## Identity ルール

identity は title ベースではありません。

- file-backed asset: `content_hash`
- `youtube`: `video_id`
- `link`: `normalized_url`

このため次が起きます。

- title が違っても同じ identity なら重複扱いになる
- soft delete 済み row も duplicate check の対象に含まれる
- 同じ identity の再作成は purge 後でないと通らない

## files 機能との保存先分離

通常の file upload と asset upload は保存先が分かれています。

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

DB に入る相対 path:

- 通常 file upload: `files/<group>/...`
- file-backed asset: `assets/<group>/...`

## Delete / Restore / Purge

`DELETE /assets/items/{id}` は常に soft delete です。

この操作では:

- row を deleted 状態にする
- DB row 自体は残る
- 所有ファイルは削除しない

物理削除は purge で行います。

- `AssetPurgeService`
- `fast_domain.assets.tasks.assets.purge_assets`

restore:

- `POST /assets/items/{id}/restore`
- `fast_domain.assets.tasks.assets.restore_assets`

verification:

- `fast_domain.assets.tasks.assets.verify_assets`
- `fast_domain.assets.tasks.arq_defs.verify_asset_job`
- `fast_domain.assets.tasks.assets.verify_failed_assets`
- `fast_domain.assets.tasks.assets.verify_stale_assets`

The current runtime split is:

- `verify_asset_job`
  - per-asset queue job used for create-time async verification
- `verify_failed_assets`
  - scheduled maintenance task registered through `arq_cron`
- `verify_stale_assets`
  - scheduled maintenance task registered through `arq_cron`

## consumer project 側で持つべき責務

consumer project 側:

- project 固有 relation table
- relation cleanup 実装
- project 固有 role semantics
- asset 使用時の業務ルール
- asset と他 entity をつなぐ workflow

generic core 側:

- asset row lifecycle
- canonical identity
- generic tag
- owned file の purge
- `uploads/assets/<group>/...` 配下の path 解決

## task / worker / CLI からの image ingestion

HTTP API を通さず sync task / worker / CLI から image asset を登録したい場合は
`SyncAssetIngestionService` を使います。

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

URL ingestion:

```python
with get_reusable_sync_transaction() as session:
    service = SyncAssetIngestionService(session=session)
    asset = service.create_or_link_image_from_url(
        url="https://example.com/cover.png",
        group="anime",
        metadata={"source_domain": "ani_dani"},
    )
```

この service の現行ポリシー:

- active duplicate は既存 asset を再利用する
- soft-deleted duplicate は error にする
- URL ingestion では timeout / retry / redirect / size / content-type を検証する
- 新規作成時は `uploads/assets/<group>/...` に保存する
- DB 失敗時の orphan file cleanup は best-effort で行う

責務境界:

- sync ingestion service は task / worker / CLI の入口として振る舞う
- URL ダウンロードと duplicate policy は sync ingestion service 側で扱う
- image の validation と detail model 構築は image strategy に揃える
- 新規 asset 永続化は service 内の下流 create 処理へまとめる

## 関連ページ

- [README.md](./README.md)
- [configuration.md](./configuration.md)
- [api_and_lifecycle.md](./api_and_lifecycle.md)

Last updated: 2026-03-28
