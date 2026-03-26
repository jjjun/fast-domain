# fast-domain: sync asset ingestion service 実装共有メモ

- 作成日: 2026-03-26
- 対象: fast-domain を利用する consumer project 開発者
- 背景: `ani_dani` 向け提案書を受けて、task 実行文脈から image asset を安全に取り込む共通基盤を fast-domain 側に追加した

## 今回追加したもの

追加した主要クラス:

- `fast_domain.assets.services.SyncAssetIngestionService`

主な責務:

- sync task / worker / CLI から image asset を create-or-link する
- `bytes` 入力から image asset を作成する
- URL から画像を取得して asset 化する
- active duplicate を増やさず既存 asset を再利用する

関連実装:

- `src/fast_domain/assets/services/sync_asset_ingestion_service.py`
- `src/fast_domain/assets/repositories/asset_item.py`

## 使い方

### 1. bytes から image asset を create-or-link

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
            "source_ref_type": "ani_dani_item_detail",
            "source_ref_id": 123,
            "ingested_by": "task:ani-dani.sync-assets",
        },
    )
```

### 2. URL から image asset を create-or-link

```python
from repom.database import get_reusable_sync_transaction

from fast_domain.assets.services import SyncAssetIngestionService


with get_reusable_sync_transaction() as session:
    service = SyncAssetIngestionService(session=session)
    asset = service.create_or_link_image_from_url(
        url="https://example.com/path/cover.png",
        group="anime",
        metadata={
            "source_domain": "ani_dani",
            "source_kind": "episode_thumbnail",
            "source_ref_type": "ani_dani_item_episode",
            "source_ref_id": 456,
            "ingested_by": "task:ani-dani.sync-assets",
        },
    )
```

## 現在の挙動

### duplicate policy

- 同一 `content_hash` の active asset があれば、その asset を返す
- 同一 `content_hash` の soft-deleted asset があれば、再作成せずエラーにする

補足:

- soft-deleted duplicate の自動 restore は現時点では行わない
- restore/purge の意味論に関わるため、必要なら別 issue で扱う

### 保存パス

- 新規作成時は `upload_kind="asset"` で保存する
- `group="anime"` の場合、保存先は `uploads/assets/anime/...`
- `storage_path` は `assets/anime/...` のような相対パスで保存される

### URL ingestion のガード

`create_or_link_image_from_url()` では次を入れている:

- timeout
- 小回数 retry
- redirect 上限
- 最大ダウンロードサイズ
- `image/*` content-type 検証
- 拡張子チェック

### 失敗時の cleanup

- upload 後に DB 永続化で失敗した場合、best-effort で保存済みファイルを削除する

## 推奨 metadata キー

strict schema ではないが、consumer project 側では次のキーを推奨する。

```json
{
  "source_domain": "ani_dani",
  "source_kind": "detail_key_visual | episode_thumbnail",
  "source_ref_type": "ani_dani_item_detail | ani_dani_item_episode",
  "source_ref_id": 123,
  "source_url": "https://...",
  "ingest_run_id": "optional",
  "ingested_by": "task:ani-dani.sync-assets"
}
```

## consumer project 側で行うこと

- source URL の巡回や抽出
- asset と domain relation table の紐付け
- `thumbnail` など project-specific role の意味付け
- 必要なら soft-deleted duplicate 発生時の運用判断

## 今回のスコープ外

- image 以外の asset type への一般化
- soft-deleted duplicate の自動 restore
- consumer project 固有の relation table 作成
- project-specific cleanup hook の追加設計

## テスト状況

実装後、assets 系テストを実行済み。

```bash
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov
```

結果:

- `131 passed, 1 skipped`

## 参照先

- `docs/guides/assets/README.md`
- `docs/guides/assets/usage.md`
- `docs/issue/active/036_sync_asset_ingestion_service_for_tasks.md`
