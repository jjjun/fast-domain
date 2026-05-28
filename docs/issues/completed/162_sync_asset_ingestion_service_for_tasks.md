# Issue #162: task 向け sync asset ingestion service の整備

## ステータス
- **作成日**: 2026-03-26
- **完了日**: 2026-03-27
- **優先度**: 中
- **複雑度**: 中
- **状態**: Completed
- **最終更新**: 2026-03-27

## 背景

`mine-py` の `ani_dani` ドメインから、task 実行経由で画像 URL を asset 化し、domain 側リンクテーブルへ紐づけるための共通基盤要望が来ている。

提案の中心は次の 3 点だった。

1. sync task から直接使える image asset の create-or-link サービス
2. URL 取得を伴う ingestion の標準ガード
3. `meta` に保存する推奨キーの整理

fast-domain の現状を確認すると、提案内容の前提には一部すでに満たしている点と、まだ不足している点がある。

## 現状実装サマリ（2026-03-26 時点）

### すでに満たしていること

1. asset 用の保存先分離と `group` 指定
- `FileUploadService.upload_file(..., upload_kind="asset", group=...)` は実装済み
- asset 作成時の `storage_path` は `assets/<group>/...` に保存される
- 関連完了 issue: `#032`

2. content hash identity の計算
- `AssetIdentityService.build_file_identity_from_upload()` / `build_file_identity_from_bytes()` が存在する
- file-backed asset の canonical identity は `content_hash`

3. async API 経由の image asset 作成
- `ImageStrategy.create_asset()` が multipart upload から image asset を作成できる
- 新規作成時の orphan file cleanup もこの経路では入っている

4. `meta` の保存先
- `AssetItemModel.meta` は JSON で保持される
- API schema でも任意 metadata を受けられる

5. sync transaction の標準 API
- `repom.database.get_reusable_sync_transaction()` への移行は完了済み
- 関連完了 issue: `#031`

### 不足していること

1. sync task から直接呼べる create-or-link service がない
- 現在の asset create は async API/strategy 中心
- sync service layer から `bytes -> 既存再利用 or 新規作成` を行う共通入口がない

2. URL ingestion の標準実装がない
- URL download, timeout, retry, size 上限, redirect 制御, content-type 検証をまとめた共通部品がない

3. duplicate 時の「再利用」ポリシーが generic service にない
- 現状は duplicate で `DuplicateResourceError` を返す設計
- task ingestion では「例外」ではなく「既存 asset を返す」挙動が必要

4. `meta` の推奨キーがガイド化されていない
- 任意 JSON は保存できるが、consumer project 間で共有する推奨キーが未整理

## 問題整理

`ani_dani` 側が欲しいのは「image asset を task/worker/CLI の sync 実行文脈から安全に asset 化する共通基盤」であり、generic `/assets/images` API の追加ではない。

そのため、fast-domain 側で必要なのは次の方針になる。

1. HTTP API とは別に sync service を追加する
2. 既存 identity / upload / asset model を再利用する
3. duplicate を例外扱いせず `create-or-link` として吸収する
4. URL ingestion の防御的ルールを service 側に閉じ込める
5. project-specific な relation 作成や role 意味付けは fast-domain に持ち込まない

## 実装方針

### 1. sync ingestion service を追加

名称案:

- `src/fast_domain/assets/services/sync_asset_ingestion_service.py`

責務:

- sync session を受け取って image asset を create-or-link する
- bytes 入力を正準ルートにする
- URL 入力は download 後に bytes ルートへ委譲する

想定 API:

- `create_or_link_image_from_bytes(...) -> AssetItemModel`
- `create_or_link_image_from_url(...) -> AssetItemModel`

初期スコープでは image に限定し、audio/video/voice への一般化は将来拡張とする。

### 2. create-or-link の基本ポリシー

1. `content_hash` を bytes から算出する
2. 同一 identity の asset を active/deleted 含めて検索する
3. active asset があればそれを返す
4. soft-deleted asset が見つかった場合は初期実装では restore せず、現行 identity ルールに従って明示エラーとする
5. 見つからない場合のみ upload + DB create を実行する

補足:

- soft-delete 済み asset を自動 restore するかは delete/purge の意味論に関わるため、本 issue ではスコープ外にする
- create-or-link の最低要件は「active duplicate を増やさない」ことに置く

### 3. URL ingestion の標準ガード

service 内部で HTTP client を使い、少なくとも次を統一する。

1. timeout
2. retry は小回数
3. 最大レスポンスサイズ上限
4. image 系 content-type と拡張子の整合確認
5. redirect 制御

実装は sync task で使いやすい sync client を優先し、ライブラリ選定は既存依存を確認して最小追加にとどめる。

### 4. orphan file cleanup

bytes から新規 asset を作る場合も、既存 async strategy と同等に次を保証する。

1. upload 後に DB 永続化が失敗したら保存済みファイルを削除する
2. identity 衝突が upload 前に判明した場合はファイルを書かない

### 5. metadata 推奨キーのガイド化

strict schema は導入せず、assets guide に「task ingestion 用推奨 meta キー」を追記する。

候補:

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

## 実装計画

1. 現行 assets service / repository を整理し、sync ingestion service の責務境界を確定する
2. `bytes -> create-or-link image asset` の sync service を実装する
3. URL download helper を追加し、guard 条件を実装する
4. unit test で duplicate reuse, upload failure cleanup, validation error を確認する
5. integration test で sync transaction 経由の create-or-link と `group` 反映を確認する
6. assets guide に task ingestion と推奨 metadata キーを追加する

## 完了基準

- [x] sync task から image asset を create-or-link できる
- [x] 同一 bytes 入力で active duplicate asset を増やさない
- [x] 新規作成時は `upload_kind="asset"` と `group` が保存パスへ反映される
- [x] DB 永続化失敗時に orphan file を残さない
- [x] URL ingestion に timeout / retry / size 上限 / redirect / content-type 検証が入る
- [x] `meta` の推奨キーがガイドに明記される
- [x] 関連 unit / integration tests が追加される

## スコープ外

- project-specific relation table の作成
- `thumbnail` など role 意味付け
- soft-deleted duplicate の自動 restore ポリシー
- image 以外の asset type への一般化

## 関連ドキュメント

- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/guides/tmp/fast_domain_asset_task_ingestion_request_for_ani_dani.md`
- `docs/guides/assets/README.md`
- `docs/guides/assets/usage.md`
- `docs/guides/assets/api_and_lifecycle.md`
- `docs/issues/completed/031_repom_reusable_sync_transaction_migration.md`
- `docs/issues/completed/032_separate_asset_and_file_upload_locations.md`
- `src/fast_domain/assets/strategies/image_strategy.py`
- `src/fast_domain/assets/services/asset_identity_service.py`
- `src/fast_domain/files/service.py`
