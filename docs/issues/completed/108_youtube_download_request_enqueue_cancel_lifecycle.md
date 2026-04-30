# Issue 108: YouTube download request enqueue/cancel lifecycle の整理

## ステータス

- 作成日: 2026-04-30
- 完了日: 2026-05-01
- 状態: completed
- 優先度: 中
- 複雑度: 中

## 問題説明

`POST /assets/youtubes/{item_id}/download-request` は、asset を `queued` に
更新してから ARQ enqueue を実行していた。そのため、DB commit と ARQ enqueue
の間で API process が停止した場合、ARQ job が存在しない `queued` asset が
残る可能性があった。

また、`PATCH /assets/youtubes/{item_id}/download` で
`download_requested=false` にしても、既に queued になった ARQ job は
cancel されず、client と operator が見る lifecycle の意味が曖昧だった。

## 対応内容

- `download-request` は enqueue 前に `download_status="queued"` を永続化しないようにした
- enqueue 前の永続状態は `download_requested=true` / `download_status="none"` とした
- enqueue 成功後に TaskLog / ARQ job id を保存し、worker がまだ状態を進めていない場合のみ `queued` にするようにした
- enqueue 失敗時は `failed` にし、TaskLog / ARQ job id を残さないことを integration test で確認した
- `PATCH download_requested=false` は `queued` asset の ARQ job abort を試みる仕様にした
- queued cancel 成功時は `download_status="none"` に戻し、TaskLog / ARQ job id をクリアするようにした
- `processing` asset の cancel は `409` で拒否し、実行中の `yt-dlp` は settings endpoint から強制停止しない仕様にした
- [Assets API And Lifecycle](../../guides/assets/api_and_lifecycle.md) と [Assets Usage](../../guides/assets/usage.md) を更新した

## 検証

```bash
poetry run pytest tests/integration_tests/assets/test_asset_crud_endpoints.py::test_request_youtube_download_enqueues_task_and_updates_lifecycle tests/integration_tests/assets/test_asset_crud_endpoints.py::test_request_youtube_download_enqueue_failure_marks_failed_without_queued_job tests/integration_tests/assets/test_asset_crud_endpoints.py::test_update_youtube_download_settings_cancels_queued_job tests/integration_tests/assets/test_asset_crud_endpoints.py::test_update_youtube_download_settings_rejects_processing_cancel --no-cov
poetry run python -m compileall -q src/fast_domain/assets
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov
poetry run e2e youtube --modes all --timeout 240 --media-probe-bytes 1024
git diff --check
```

- focused integration tests: 4 passed
- assets test suite: 295 passed, 1 skipped
- runtime E2E: normal / audio_only / video_only / split_av download probes passed against `http://localhost:8112`
- compile / diff check: passed

## 関連ドキュメント

- [#107: YouTube asset download API リファクタリング候補の整理と第一弾対応](./107_youtube_download_api_refactor_candidates.md)
- [Assets API And Lifecycle](../../guides/assets/api_and_lifecycle.md)
- [Assets Usage](../../guides/assets/usage.md)
- [Assets Configuration](../../guides/assets/configuration.md)
