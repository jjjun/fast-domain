# Issue: YouTube asset の download 済み media を削除する endpoint / task

## ステータス
- **作成日**: 2026-05-01
- **着手日**: 2026-05-01
- **完了日**: 2026-05-01
- **優先度**: 中
- **複雑度**: 中
- **状態**: completed

## 問題説明
YouTube asset には `yt-dlp` で動画本体を download し、親 YouTube asset が所有する media file として管理する機能がある。

現行実装では、download 済み file は `AssetItemYoutubeModel` の以下の field に保存される。

- `download_storage_path`
- `download_audio_storage_path`
- `download_video_storage_path`
- `download_size_bytes`
- `download_audio_size_bytes`
- `download_video_size_bytes`
- `download_status`
- `downloaded_at`
- `download_requested_at`
- `download_started_at`
- `download_finished_at`
- `download_task_log_id`
- `download_arq_job_id`

download 済み file の配信は以下の media endpoint で行われる。

- `GET /media/assets/{item_id}/download`
- `GET /media/assets/{item_id}/download/audio`
- `GET /media/assets/{item_id}/download/video`

一方で、間違って download した YouTube media だけを削除する endpoint / task は存在しない。現状で物理削除するには、親 asset を soft delete した上で purge する必要があり、YouTube asset の metadata / tags / source / visibility / thumbnail などを残したまま download 済み media だけを消す運用ができない。

既存の `DELETE /assets/items/{item_id}` は asset 全体の soft delete であり、download file だけの削除には使えない。`AssetPurgeService` は purge 時に YouTube thumbnail と download 済み media を削除するが、これは親 asset の物理削除と一体で動く。

## 期待される動作
YouTube asset 自体は残したまま、download 済み media file だけを削除できる。

期待する基本仕様:

- 管理者 API から対象 YouTube asset の download 済み file を削除できる
- Invoke task から単一または複数 asset の download 済み file を削除できる
- 削除後は `download_*_content_url` が `null` になる
- 削除後は同じ asset が自動で再 download されないように `download_requested=false` に戻す
- 削除対象は YouTube download media のみで、以下は残す
  - 親 `AssetItemModel`
  - YouTube detail row
  - YouTube metadata
  - thumbnail file / `thumbnail_storage_path`
  - tags
  - source
  - visibility
- download 処理中の asset は削除しない
- queued の asset は、既存の queued cancel と同じ考え方で扱うか、明示的に拒否する

推奨 API:

```text
DELETE /assets/youtubes/{item_id}/download
```

レスポンスは `AssetItemYoutubeResponse` を返し、削除後の状態を client がそのまま確認できるようにする。

推奨 task:

```text
assets.youtube.delete-downloads
```

task は `asset_ids` 指定を主用途にし、誤削除を避けるため初期実装では全件削除の default 実行を避ける。

## 現状確認メモ
確認した主な実装箇所:

- `src/fast_domain/assets/models/asset_item_youtube.py`
  - YouTube download の mode / status / storage path / lifecycle field を保持している
- `src/fast_domain/assets/services/youtube_download_service.py`
  - download 成功時に file を保存し、古い download file は置き換え後に削除する
  - download 済み file だけを削除して state を reset する公開 service はまだない
- `src/fast_domain/assets/api/routes.py`
  - `PATCH /assets/youtubes/{item_id}/download` は download 設定更新
  - `POST /assets/youtubes/{item_id}/download-request` は ARQ enqueue
  - `DELETE /assets/youtubes/{item_id}/download` 相当は未実装
- `src/fast_domain/assets/tasks/assets/youtube.py`
  - `assets.youtube.download`
  - `assets.youtube.download-failed`
  - download 済み file 削除 task は未実装
- `src/fast_domain/assets/services/asset_purge_service.py`
  - purge 時に YouTube thumbnail と download 済み media file を削除する
  - 親 asset を残した partial delete には対応していない
- `src/fast_domain/assets/serializers.py`
  - `download_*_content_url` は storage path の有無から生成されるため、path を `None` に戻せば API response 上も消える

## 実装計画
1. `YoutubeDownloadService` か専用 service に、download 済み media file だけを削除する処理を追加する。
   - 対象 path は `download_storage_path` / `download_audio_storage_path` / `download_video_storage_path`
   - upload root 配下の path のみ削除する
   - 存在しない file は idempotent に扱う
   - 削除成功後、path / size / lifecycle field を reset する

2. 削除後の state reset ルールを明確化する。
   - `download_requested=false`
   - `download_status="none"`
   - `download_storage_path=None`
   - `download_audio_storage_path=None`
   - `download_video_storage_path=None`
   - `download_size_bytes=0`
   - `download_audio_size_bytes=0`
   - `download_video_size_bytes=0`
   - `downloaded_at=None`
   - `download_started_at=None`
   - `download_finished_at=None`
   - `download_error=""`
   - `download_task_log_id=None`
   - `download_arq_job_id=None`
   - `download_mode` は維持する

3. lifecycle conflict の扱いを実装する。
   - `processing` は endpoint では `409`、task では `skipped_processing`
   - `queued` は既存 `_cancel_youtube_download_request_if_queued()` と同等の cancel を試すか、初期実装では `409` / `skipped_queued` として明示拒否する
   - `manual` は file path がある場合でも operator 管理状態のため、初期実装では `409` / `skipped_manual` を推奨する

4. admin endpoint を追加する。
   - `DELETE /assets/youtubes/{item_id}/download`
   - YouTube asset 以外は `404`
   - 削除対象がない場合は idempotent に `200` とし、現在の asset response を返す
   - `processing` など削除不可状態は `409`

5. Invoke task を追加する。
   - task name: `assets.youtube.delete-downloads`
   - `asset_ids` 必須または明示指定を強く推奨
   - `item_scoped=True` を付け、API 経由 task 実行でも単一 item operation として扱えるようにする
   - result は `deleted_count` / `skipped_count` / `failed_count` と item 別 status を返す

6. serializer / schema の変更が必要か確認する。
   - 基本的には既存 field の値が reset されれば `download_*_content_url` は `null` になる
   - 削除結果専用 response model が必要なら `AssetItemYoutubeDownloadDeleteResponse` を追加する

7. guide を更新する。
   - `docs/guides/assets/README.md`
   - `docs/guides/assets/api_and_lifecycle.md`
   - 必要に応じて `docs/guides/assets/usage.md`

8. テストを追加する。
   - service integration test:
     - download path が削除され DB field が reset される
     - missing file でも DB state が reset される
     - processing / manual / queued の扱い
   - endpoint integration test:
     - admin が `DELETE /assets/youtubes/{item_id}/download` で削除できる
     - unauthenticated は `401`
     - non-admin は `403`
     - YouTube 以外は `404`
     - 削除後に `/media/assets/{item_id}/download*` が `404`
   - task unit / integration test:
     - `asset_ids` 指定で delete service を呼ぶ
     - status 集計が期待通り

## 完了基準
- `DELETE /assets/youtubes/{item_id}/download` が追加され、admin only の contract を満たす
- `assets.youtube.delete-downloads` task が追加される
- YouTube download 済み media file だけが物理削除され、親 asset / metadata / thumbnail は残る
- 削除後、asset response の `download_content_url` / `download_audio_content_url` / `download_video_content_url` が `null` になる
- 削除後、通常の download candidate query が意図せず同じ asset を即再 download しない
- processing 中の download を誤って削除しない
- unit / integration tests が追加される
- assets guide と API lifecycle guide が更新される
- broad assets change として、通常 assets pytest と YouTube runtime E2E の実行可否が最終報告に記録される

## 対応内容
- `YoutubeDownloadService.delete_download()` / `delete_downloads()` を追加し、download 済み media file の物理削除と DB state reset を実装した。
- `DELETE /assets/youtubes/{item_id}/download` を追加した。
- `assets.youtube.delete-downloads` task を追加した。`asset_ids` は必須。
- 削除後は `download_requested=false` / `download_status="none"` になり、download storage paths / sizes / TaskLog / ARQ job ids / lifecycle timestamps が clear される。
- `queued` / `processing` / `manual` は endpoint では `409`、task/service では skipped status として扱う。
- guide と tests を追加・更新した。

## 検証
```bash
poetry run pytest tests/integration_tests/assets/test_youtube_download_service.py tests/integration_tests/assets/test_asset_crud_endpoints.py::test_request_youtube_download_enqueues_task_and_updates_lifecycle tests/integration_tests/assets/test_asset_crud_endpoints.py::test_delete_youtube_download_media_resets_download_state tests/integration_tests/assets/test_asset_crud_endpoints.py::test_delete_youtube_download_media_rejects_processing tests/unit_tests/assets/test_youtube_tasks.py --no-cov -q
poetry run pytest tests/integration_tests/assets/test_asset_media_routes.py::test_thumbnail_and_screenshot_cache_control_respects_asset_visibility --no-cov -q
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov
poetry run python -m compileall -q src/fast_domain/assets
git diff --check
```

- focused tests: 23 passed
- regression check for touched media route: 1 passed
- assets suite: 302 passed, 1 skipped
- compile / diff check: passed

Runtime E2E:

```bash
poetry run e2e youtube
$env:PYTHONIOENCODING='utf-8'; poetry run e2e youtube
```

- 1 回目は Windows cp932 環境で Redis bootstrap log の `✅` 出力が `UnicodeEncodeError` になり server startup に失敗した。
- 2 回目は `PYTHONIOENCODING=utf-8` で server は起動したが、admin login 時に Postgres `localhost:5434` へ接続できず HTTP 500 で失敗した。
- 未検証リスク: 実 runtime server / Postgres / Redis / yt-dlp を使った YouTube API download flow との結合確認は、この環境では未完了。

## 関連ドキュメント
- [Assets Guide](../../guides/assets/README.md)
- [Assets API And Lifecycle](../../guides/assets/api_and_lifecycle.md)
- [Assets Testing](../../guides/testing/assets_testing.md)
- [#099: YouTube asset の yt-dlp ダウンロードタスク追加](../completed/099_youtube_asset_download_task.md)
- [#104: YouTube download request lifecycle status](../completed/104_youtube_download_request_lifecycle_status.md)
- [#108: YouTube download request enqueue/cancel lifecycle の整理](../completed/108_youtube_download_request_enqueue_cancel_lifecycle.md)
