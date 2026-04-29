# Issue: assets 機能のリファクタリング - perf / security / structure / tests

## ステータス

- **作成日**: 2026-04-29
- **状態**: active
- **優先度**: 中-高
- **対象**: `src/fast_domain/assets/`

## 概要

`src/fast_domain/assets/` 全体を確認し、以下の観点で残課題を整理する。
完了済みの #067 と重複しないよう、現行コードに残っている改善候補だけを扱う。

- **PERF**: 不要な eager load、逐次 I/O、重いリソースの毎回生成
- **SEC**: SSRF / path traversal / Cache-Control / エラー情報露出
- **STRUCT**: sync service、media route、upload handler の重複
- **TEST**: yt-dlp wrapper、Playwright guard、Cache-Control、path traversal の不足

## 対応済み

### SEC-2: purge の path traversal 防御

- `AssetPurgeService._delete_single_file()` で削除対象を `upload_root.resolve()` 配下に限定した。
- 絶対パスや `..` を含む相対パスで `upload_root` 外を指す場合は削除しない。
- 回帰テストを追加した。

### SEC-3: media delivery の Cache-Control 整合

- media / thumbnail / screenshot / YouTube download の Cache-Control を visibility aware に共通化した。
- `public` のみ `public, max-age=3600` を返す。
- `authenticated` / `admin` は `private, no-store` を返す。
- media / thumbnail / screenshot / download の回帰テストを追加した。

### SEC-4: link site check のエラー文言露出抑制

- `LinkSiteCheckService` が外部向けに返す例外メッセージをカテゴリ化した。
- URL を含む raw exception message を `SiteCheckResult.message` に返さない。
- 詳細はログに残し、レスポンス相当の値は `invalid_url` / `timeout` / `connection_error` / `site_check_error` に限定した。
- 回帰テストを追加した。

### PERF-3: Link screenshot の Playwright browser 再利用

- `sync_screenshots()` の batch 処理で browser を 1 回だけ起動し、各 link は context を使い捨てる構成にした。
- 単体 `_capture_screenshot()` は従来通り単発起動で使えるよう維持した。
- browser が不要な skipped/manual のみの batch では browser を起動しない。
- 回帰テストを追加した。

### PERF-4: 候補 query の不要な `joinedload(asset_item)` 削除

- thumbnail / site check / screenshot / YouTube download の候補取得で、処理に使っていない `joinedload(asset_item)` を削除した。
- 単体 asset 取得経路は従来通り repository から親 asset を読む。

### STRUCT-2: ファイル保存 helper 共通化

- `assets.services.storage_helpers.save_or_overwrite_asset_file()` を追加した。
- YouTube thumbnail / link screenshot / YouTube download の保存処理を helper 経由にした。
- 既存 path overwrite、新規保存、source file move、upload root 外 path 拒否の unit test を追加した。

### STRUCT-3: upload / delete handler 共通化

- YouTube thumbnail と link screenshot の upload/delete handler を共通 helper に寄せた。
- 画像 byte validation、旧ファイル削除、upload、status/synced_at 更新、commit/refresh/serialize の重複を削減した。

### STRUCT-1: retryable candidate query の共通化

- `assets.services.candidate_query.apply_retryable_mode_filters()` を追加した。
- link site check / link screenshot / YouTube thumbnail / YouTube download の `new` / `failed` / `stale` / `all` mode 分岐を共通 helper に寄せた。
- commit / rollback / per-item retry state 更新のテンプレート化は未対応。

### STRUCT-6: `assets.youtube.download_failed` の cron 仕様確認

- guide で `assets.youtube.download` と `assets.youtube.download-failed` は `no default cron schedule` と明記済みであることを確認した。
- 実装も `arq_cron is None` のまま維持し、その仕様を unit test で固定した。

### STRUCT-4 / STRUCT-5: 近接範囲の整理

- `serve_asset_media()` でも既存の `_resolve_and_validate_file_path()` を使うようにして path 解決を共通化した。
- `routes.py` 内の `datetime` / `file_upload_service` の関数内 import をモジュール先頭に寄せた。

### TEST-1: `YoutubeDlpDownloadClient` の unit test

- subprocess 呼び出し、command 組み立て、例外整形、`.part` / `.json` 除外、最大ファイル選択の unit test を追加した。

### TEST-5: candidate query mode の境界条件

- YouTube download failed candidates の retry window、max retries、disabled、force、`download_requested` の境界を追加確認した。
- site check / screenshot / thumbnail の stale candidate が各 service 固有 timestamp と status を尊重することを追加確認した。

## 未対応 / 残課題

### PERF-1: detail relationship の lazy strategy 見直し

- `AssetItemModel` の detail relationship が `lazy="selectin"` で、type と無関係な detail query が走る可能性がある。
- `noload` + type-aware loader、または明示的な loader option の設計が必要。
- serializer / API / service の既存 contract を保ったまま段階的に PoC する。

### PERF-2: sync 系 service の逐次処理

- screenshot は browser 再利用済みだが、各 item の DB 更新処理自体は逐次。
- thumbnail / site check は I/O bound なので thread pool 等の bounded parallelism を検討する。
- YouTube download は重いため、service 内並列化ではなく worker concurrency / task limit の設計確認が必要。
- 現行 service は単一 SQLAlchemy `Session` を保持し、item ごとに commit/rollback するため、単純な ThreadPool 化は session safety を壊す。並列化する場合は item ごとに独立 session を作る worker 関数へ分離する必要がある。

### SEC-1: DNS rebinding 対策

- URL validation と実 fetch の間で DNS が再解決される。
- IP pinning、fetch 層の再検証、allowlist 運用の明文化を検討する。
- httpx / Playwright / requests 相当の接続層に影響するため、独立した設計タスクとして扱う。

### STRUCT-1: retryable sync service 共通化

- `LinkScreenshotSyncService` / `LinkSiteCheckService` / `YoutubeThumbnailSyncService` / `YoutubeDownloadService` に retry / commit / rollback の重複が残る。
- candidate query、`joinedload`、保存処理の重複は削減済み。
- 次に進めるなら per-item processing template を共通化する。ただし commit/rollback と service 固有の success/failure status が絡むため、先に小さな adapter interface を設計する。

## 確認済みテスト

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
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov -q
```

結果: 265 passed, 1 skipped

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
