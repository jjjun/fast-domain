# Issue: assets 機能の refactoring - perf / security / structure / tests

## ステータス

- **作成日**: 2026-04-29
- **状態**: active
- **優先度**: 中-高
- **対象**: `src/fast_domain/assets/`

## 概要

`src/fast_domain/assets/` 全体を確認し、perf / security / structure / tests の観点で残課題を整理する。
完了済みの #067 と重複しないよう、現行コードに残っている改善点だけを扱う。

## 対応済み

### SEC-1: DNS rebinding / SSRF 対策

- `external_fetch_allowed_hosts` で未許可の public host を拒否するテストを追加した。
- `assets.services.guarded_httpx` を追加し、httpx 系 fetch で接続直前の DNS 解決結果を検証してから、その IP に TCP 接続するようにした。
- HTTP `Host`、TLS SNI、証明書検証は元 hostname のまま維持する。
- 対象は link metadata、link site check、image ingestion from URL、YouTube metadata、YouTube thumbnail sync。
- redirect target も既存 guard で検証してから、次の接続時に同じ pinned transport を通る。
- `SyncAssetIngestionService` の image ingestion from URL を guarded httpx client に移行した。
- Playwright screenshot の route handler を `route.continue_()` から guarded httpx fetch + `route.fulfill()` に移行した。
- screenshot の initial document / subresource fetch は接続直前の DNS 検証と pinned TCP 接続を通る。service worker は context で block する。
- production / assets configuration guide に、guarded transport と worker egress restriction の位置づけを明記した。

### SEC-2: purge の path traversal 防御

- `AssetPurgeService._delete_single_file()` で削除対象を `upload_root.resolve()` 配下に限定した。
- 絶対パスや `..` を含む相対パスで `upload_root` 外を指す場合は削除しない。
- 回帰テストを追加した。

### SEC-3: media delivery の Cache-Control 整備

- media / thumbnail / screenshot / YouTube download の Cache-Control を visibility aware に共通化した。
- `public` のみ `public, max-age=3600` を返す。
- `authenticated` / `admin` は `private, no-store` を返す。
- media / thumbnail / screenshot / download の回帰テストを追加した。

### SEC-4: link site check のエラー情報露出抑制

- `LinkSiteCheckService` が外部向けに返す例外メッセージをカテゴリ化した。
- URL を含む raw exception message を `SiteCheckResult.message` に返さない。
- 詳細はログに残し、レスポンス相当の値は `invalid_url` / `timeout` / `connection_error` / `site_check_error` に限定した。
- 回帰テストを追加した。

### PERF-1: detail relationship の lazy strategy 見直し

- `AssetItemModel` の detail relationship と tags を `lazy="noload"` に変更した。
- API / service / sync service の detail が必要な read path に明示的な loader option を追加した。
- 全 detail を読む response contract 用の loader と、type-aware loader を repository に追加した。
- 作成直後の response contract を保つため、persist helper で親 asset に detail model を再関連付けするようにした。
- 直接 model relationship を読む integration test は、必要な detail を明示ロードする形に更新した。

### PERF-2: sync 系 service の bounded external I/O

- `assets.services.bounded_parallel.run_bounded_in_order()` を追加した。
- `site_check_parallelism` と `thumbnail_sync_parallelism` を追加し、既定値 `1` で従来の逐次処理を維持した。
- `LinkSiteCheckService` は batch 実行時に link URL の HTTP check だけを bounded parallel にできるようにした。
- `YoutubeThumbnailSyncService` は batch 実行時に thumbnail download / image validation だけを bounded parallel にできるようにした。
- DB 更新、retry counter 更新、file persistence、commit/rollback は従来通り task session 上で逐次実行する。
- helper と service の unit test を追加した。

### PERF-3: Link screenshot の Playwright browser 再利用

- `sync_screenshots()` の batch 処理で browser を 1 回だけ起動し、各 link は context を使い捨てる構成にした。
- 単体 `_capture_screenshot()` は従来通り単発起動で使えるよう維持した。
- browser が不要な skipped/manual のみの batch では browser を起動しない。
- 回帰テストを追加した。

### PERF-4: 候補 query の不要な `joinedload(asset_item)` 削除

- thumbnail / site check / screenshot / YouTube download の候補取得で、処理に使っていない `joinedload(asset_item)` を削除した。
- 単体 asset 取得経路は repository から必要な detail を明示ロードする。

### STRUCT-1: retryable sync service 共通化

- `assets.services.candidate_query.apply_retryable_mode_filters()` を追加した。
- link site check / link screenshot / YouTube thumbnail / YouTube download の `new` / `failed` / `stale` / `all` mode 分岐を共通 helper に寄せた。
- `assets.services.sync_item_persistence` を追加し、per-item の commit、失敗時 rollback、失敗状態の best-effort 永続化を共通化した。
- `LinkSiteCheckService` / `LinkScreenshotSyncService` / `YoutubeThumbnailSyncService` / `YoutubeDownloadService` の例外時 failure persistence を helper 経由にした。
- helper の unit test と対象 service の回帰テストで、失敗継続と既存 transaction contract を確認した。

### STRUCT-2: ファイル保存 helper 共通化

- `assets.services.storage_helpers.save_or_overwrite_asset_file()` を追加した。
- YouTube thumbnail / link screenshot / YouTube download の保存処理を helper 経由にした。
- 既存 path overwrite、新規保存、source file move、upload root 外 path 拒否の unit test を追加した。

### STRUCT-3: upload / delete handler 共通化

- YouTube thumbnail と link screenshot の upload/delete handler を共通 helper に寄せた。
- 画像 byte validation、旧ファイル削除、upload、status/synced_at 更新、commit/refresh/serialize の重複を削減した。

### STRUCT-4 / STRUCT-5: 近接範囲の整理

- `serve_asset_media()` でも既存の `_resolve_and_validate_file_path()` を使うようにして path 解決を共通化した。
- `routes.py` 内の `datetime` / `file_upload_service` の関数内 import をモジュール先頭に寄せた。

### STRUCT-6: `assets.youtube.download_failed` の cron 仕様確認

- guide で `assets.youtube.download` と `assets.youtube.download-failed` は `no default cron schedule` と明記済みであることを確認した。
- 実装も `arq_cron is None` のまま維持し、その仕様を unit test で固定した。

### TEST-1 / TEST-5: テスト補強

- `YoutubeDlpDownloadClient` の subprocess 呼び出し、command 組み立て、例外整形、`.part` / `.json` 除外、最大ファイル選択の unit test を追加した。
- YouTube download failed candidates の retry window、max retries、disabled、force、`download_requested` の境界を追加確認した。
- site check / screenshot / thumbnail の stale candidate が各 service 固有 timestamp と status を尊重することを追加確認した。

## 未対応 / 残課題

### PERF-2: sync 系 service の追加並列化

- site check / thumbnail の外部 I/O は opt-in parallelism に対応済み。
- screenshot は browser 再利用済みだが、Playwright context の並列化はリソース消費が大きいため別タスクで検討する。
- YouTube download は重い処理のため、service 内並列化ではなく worker concurrency / task limit の設定確認を優先する。
- DB 更新まで並列化する場合は、item ごとに独立 session を作る worker 関数へ分離する必要がある。

## 確認済みテスト

```bash
poetry run pytest tests/unit_tests/assets/test_link_screenshot_sync_service.py tests/unit_tests/assets/test_guarded_httpx.py --no-cov -q
```

結果: 22 passed

```bash
poetry run pytest tests/unit_tests/assets/test_sync_asset_ingestion_service.py tests/unit_tests/assets/test_guarded_httpx.py tests/unit_tests/assets/test_url_fetch_guard.py tests/integration_tests/assets/test_sync_asset_ingestion_flow.py --no-cov -q
```

結果: 24 passed

```bash
poetry run pytest tests/unit_tests/assets/test_guarded_httpx.py tests/unit_tests/assets/test_url_fetch_guard.py tests/unit_tests/assets/test_link_site_check_service.py tests/unit_tests/assets/test_youtube_thumbnail_sync_service.py --no-cov -q
```

結果: 34 passed

```bash
poetry run pytest tests/unit_tests/assets/test_guarded_httpx.py tests/unit_tests/assets/test_url_fetch_guard.py tests/unit_tests/assets/test_link_site_check_service.py tests/unit_tests/assets/test_youtube_thumbnail_sync_service.py tests/unit_tests/assets/test_link_strategy_metadata.py tests/unit_tests/assets/test_youtube_api_title.py --no-cov -q
```

結果: 41 passed, 1 skipped

```bash
poetry run pytest tests/unit_tests/assets/test_link_strategy_metadata.py tests/unit_tests/assets/test_youtube_api_title.py --no-cov -q
```

結果: 7 passed, 1 skipped

```bash
poetry run pytest tests/unit_tests/assets/test_youtube_dlp_download_client.py --no-cov -q
```

結果: 7 passed

```bash
poetry run pytest tests/unit_tests/assets/test_link_site_check_service.py tests/unit_tests/assets/test_link_screenshot_sync_service.py tests/unit_tests/assets/test_youtube_thumbnail_sync_service.py tests/integration_tests/assets/test_youtube_download_service.py tests/integration_tests/assets/test_asset_failed_retry_policy.py --no-cov -q
```

結果: 42 passed

```bash
poetry run pytest tests/unit_tests/assets/test_storage_helpers.py tests/unit_tests/assets/test_youtube_thumbnail_sync_service.py tests/unit_tests/assets/test_link_screenshot_sync_service.py tests/integration_tests/assets/test_youtube_download_service.py --no-cov -q
```

結果: 32 passed

```bash
poetry run pytest tests/integration_tests/assets/test_asset_crud_endpoints.py tests/integration_tests/assets/test_asset_link_endpoint.py tests/integration_tests/assets/test_asset_media_routes.py --no-cov -q
```

結果: 36 passed

```bash
poetry run pytest tests/unit_tests/assets/test_arq_worker.py tests/integration_tests/assets/test_asset_failed_retry_policy.py tests/unit_tests/assets/test_link_site_check_service.py tests/unit_tests/assets/test_link_screenshot_sync_service.py tests/unit_tests/assets/test_youtube_thumbnail_sync_service.py tests/integration_tests/assets/test_youtube_download_service.py --no-cov -q
```

結果: 49 passed

```bash
poetry run pytest tests/unit_tests/assets/test_asset_create_service.py tests/integration_tests/assets/test_asset_link_model.py tests/integration_tests/assets/test_asset_verification.py tests/integration_tests/assets/test_sync_asset_ingestion_flow.py --no-cov -q
```

結果: 11 passed

```bash
poetry run pytest tests/unit_tests/assets/test_sync_item_persistence.py tests/unit_tests/assets/test_link_site_check_service.py tests/unit_tests/assets/test_link_screenshot_sync_service.py tests/unit_tests/assets/test_youtube_thumbnail_sync_service.py tests/integration_tests/assets/test_youtube_download_service.py --no-cov -q
```

結果: 44 passed

```bash
poetry run pytest tests/unit_tests/assets/test_bounded_parallel.py tests/unit_tests/assets/test_link_site_check_service.py tests/unit_tests/assets/test_youtube_thumbnail_sync_service.py tests/unit_tests/assets/test_asset_tasks.py tests/unit_tests/assets/test_youtube_tasks.py tests/unit_tests/assets/test_link_tasks.py --no-cov -q
```

結果: 71 passed

```bash
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov -q
```

結果: 283 passed, 1 skipped

```bash
poetry run python -m fast_domain.scripts.video_asset_verification_e2e --cases all
```

結果: completed

## 関連ドキュメント

- [Assets Guide](../../guides/assets/README.md)
- [Assets Testing Guide](../../guides/testing/assets_testing.md)
- [#067: assets 機能のリファクタリング (BC/DUP/PERF)](../completed/067_assets_refactoring_backward_compat_duplicate_performance.md)
- [#088: external_url_fetch_ssrf_controls](../completed/088_external_url_fetch_ssrf_controls.md)
- [#089: playwright_screenshot_sandbox_and_limits](../completed/089_playwright_screenshot_sandbox_and_limits.md)
- [#090: upload_and_image_processing_dos_limits](../completed/090_upload_and_image_processing_dos_limits.md)
- [#093: asset_failed_retry_policy](../completed/093_asset_failed_retry_policy.md)
