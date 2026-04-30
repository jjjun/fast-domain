# Issue 107: YouTube asset download API リファクタリング候補の整理と第一弾対応

## ステータス

- 作成日: 2026-04-30
- 完了日: 2026-04-30
- 状態: completed
- 優先度: 中
- 複雑度: 中

## 背景

YouTube asset download API と `YoutubeDownloadService` には、security、
lifecycle、重複コード、レスポンス表現の観点で複数の改善候補があった。
この issue では候補を棚卸しし、互換性を保ったまま実装できる第一弾を対応した。

## 実装した内容

- `yt-dlp` コマンド生成を共通 helper に整理
- `yt-dlp` URL の前に `--` を入れ、URL が option と解釈されないようにした
- `youtube_download_max_file_size_bytes` を `yt-dlp --max-filesize` に渡し、保存前検証も維持
- 外部 tool error を保存・返却前に sanitize / truncate する helper を追加
- duplicate TaskLog bypass helper は `item_scoped=True` task のみ利用可能にした
- `assets.youtube.download` task を `item_scoped=True` として宣言
- client 向け `download-request` は `manual` status を `409` で拒否し、enqueue は `force=false` に変更
- `download_arq_job_id` は空文字ではなく nullable として扱うようにした
- YouTube / Link detail fetch の 404 helper を追加し、API route の重複を一部削減
- YouTube download media response は拡張子から media type を推定し、inline response とした
- `docs/guides/assets/api_and_lifecycle.md` と `docs/guides/assets/configuration.md` に現行仕様を反映

## 別 issue に切り出した内容

- ARQ enqueue と DB lifecycle 更新の原子性
- `PATCH /assets/youtubes/{id}/download` による queued job cancel / disable semantics

切り出し先:

- [#108: YouTube download request enqueue/cancel lifecycle の整理](../active/108_youtube_download_request_enqueue_cancel_lifecycle.md)

## 検証

```bash
poetry run pytest tests/integration_tests/assets/test_youtube_download_service.py tests/integration_tests/assets/test_asset_crud_endpoints.py::test_request_youtube_download_enqueues_task_and_updates_lifecycle tests/integration_tests/assets/test_asset_crud_endpoints.py::test_request_youtube_download_rejects_manual_status tests/integration_tests/assets/test_asset_media_routes.py::test_youtube_download_media_public_allows_file_download tests/unit_tests/invoke/test_invoke_service.py::TestEnqueueInvokeTask --no-cov
poetry run python -m compileall -q src/fast_domain/assets src/fast_domain/invoke
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov
poetry run e2e youtube --modes all --timeout 240 --media-probe-bytes 1024
git diff --check
```

- focused tests: 13 passed
- assets test suite: 290 passed, 1 skipped
- runtime E2E: normal / audio_only / video_only / split_av download probes passed against `http://localhost:8112`
- diff check: passed

## 関連ドキュメント

- [Assets API And Lifecycle](../../guides/assets/api_and_lifecycle.md)
- [Assets Configuration](../../guides/assets/configuration.md)
- [Assets Testing](../../guides/testing/assets_testing.md)
