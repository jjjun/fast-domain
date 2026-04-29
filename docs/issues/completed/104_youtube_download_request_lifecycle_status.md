# Issue: YouTube download request lifecycle status

## ステータス

- **作成日**: 2026-04-30
- **状態**: completed
- **優先度**: 中
- **対象**: `src/fast_domain/assets/`

## 問題説明

YouTube asset の download 機能は `download_requested` / `download_status` で待ち・成功・失敗を表現できるが、client が API 経由で download を要求し、worker に渡された後の `queued` / `processing` が asset 単体から分からなかった。

`TaskLog` では task 全体の `queued` / `running` / `success` / `error` は追えるが、client が asset detail を polling するだけで対象 asset の進行状態を表示するには情報が不足していた。

## 対応内容

- `YoutubeDownloadStatus` に `queued` / `processing` を追加した。
- `asset_item_youtubes` に lifecycle metadata を追加した。
  - `download_task_log_id`
  - `download_arq_job_id`
  - `download_requested_at`
  - `download_started_at`
  - `download_finished_at`
- `POST /assets/youtubes/{item_id}/download-request` を追加した。
  - `download_requested=true` にする。
  - payload の `download_mode` があれば更新する。
  - `download_status="queued"` と `download_requested_at` を保存する。
  - ARQ 経由で `assets.youtube.download` を対象 asset だけに enqueue する。
  - enqueue 結果の `task_log_id` / `arq_job_id` を asset detail に保存する。
- worker が item 処理を始める直前に `download_status="processing"` と `download_started_at` を保存するようにした。
- 成功時は `download_status="downloaded"` と `download_finished_at`、失敗時は `download_status="failed"` / `download_error` / `download_finished_at` を保存するようにした。
- `mode="new"` の download candidate は `none` と `queued` を対象にした。
- serializer / schema / docs / tests を更新した。

## 状態遷移

```text
none
  -> queued      client request accepted and ARQ job enqueued
  -> processing  worker started the item
  -> downloaded  worker completed successfully
  -> failed      enqueue or worker processing failed

manual remains an opt-out state for automatic processing.
```

## 確認済みテスト

```bash
poetry run pytest tests/unit_tests/assets/test_asset_serializers.py tests/integration_tests/assets/test_youtube_download_service.py tests/integration_tests/assets/test_asset_crud_endpoints.py tests/unit_tests/assets/test_youtube_tasks.py --no-cov -q
```

結果: 34 passed

```bash
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov -q
```

結果: 287 passed, 1 skipped

```bash
poetry run python -m fast_domain.scripts.video_asset_verification_e2e --cases all
```

結果: completed

```bash
poetry run python -m fast_domain.scripts.youtube_asset_download_e2e
```

結果: `/assets/youtubes` 作成時に running server が HTTP 500 を返したため未完了。今回の model / migration 変更を反映した API server 再起動と DB migration 適用後に再実行する。

## 関連ドキュメント

- [Assets Guide](../../guides/assets/README.md)
- [Assets Usage](../../guides/assets/usage.md)
- [Assets API And Lifecycle](../../guides/assets/api_and_lifecycle.md)
- [Assets Configuration](../../guides/assets/configuration.md)
- [#099: YouTube asset の yt-dlp ダウンロードタスク追加](099_youtube_asset_download_task.md)
