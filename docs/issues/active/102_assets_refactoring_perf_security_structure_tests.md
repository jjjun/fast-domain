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

## 今回対応済み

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

### STRUCT-4 / STRUCT-5: 近接範囲の整理

- `serve_asset_media()` でも既存の `_resolve_and_validate_file_path()` を使うようにして path 解決を共通化した。
- `routes.py` 内の `datetime` / `file_upload_service` の関数内 import をモジュール先頭に寄せた。

## 未対応 / 残課題

### PERF-1: detail relationship の lazy strategy 見直し

- `AssetItemModel` の detail relationship が `lazy="selectin"` で、type と無関係な detail query が走る可能性がある。
- `noload` + type-aware loader、または明示的な loader option の設計が必要。

### PERF-2: sync 系 service の逐次処理

- thumbnail / site check / screenshot / YouTube download が候補ごとに逐次処理になっている。
- I/O bound な処理は安全な並列化、YouTube download は worker concurrency と limit の設計確認が必要。

### PERF-3: Link screenshot の Playwright 起動再利用

- 1 link ごとに Playwright browser を起動している。
- `sync_screenshots` 単位で browser を起動し、context/page を使い捨てる構成を検討する。

### PERF-4: 候補 query の不要な `joinedload(asset_item)`

- thumbnail / site check / screenshot / download の候補取得で `joinedload(asset_item)` が常に付いている。
- 処理本体で親 asset を使わない箇所は削除または明示 loader に寄せる。

### SEC-1: DNS rebinding 対策

- URL validation と実 fetch の間で DNS が再解決される。
- IP pinning、fetch 層の再検証、allowlist 運用の明文化を検討する。

### STRUCT-1: retryable sync service 共通化

- `LinkScreenshotSyncService` / `LinkSiteCheckService` / `YoutubeThumbnailSyncService` / `YoutubeDownloadService` に retry / commit / rollback / candidate query の重複がある。
- `RetryableAssetSyncMixin` や query builder のような共通基盤を検討する。

### STRUCT-2: ファイル保存 helper 共通化

- thumbnail / screenshot / YouTube download の保存処理に重複がある。
- `save_or_overwrite_asset_file(...)` のような helper への切り出しを検討する。

### STRUCT-3: upload / delete handler 共通化

- YouTube thumbnail と link screenshot の upload/delete handler がほぼ同形。
- file-backed sub-resource 用 helper の切り出しを検討する。

### STRUCT-6: `assets.youtube.download_failed` の cron 仕様確認

- 他の failed retry task と違い `arq_cron` がない。
- YouTube download は opt-in のため、cron 化するか手動 invoke 前提を docs に明記するかを判断する。

### TEST-1: `YoutubeDlpDownloadClient` の unit test

- subprocess 呼び出し、例外整形、`.part` / `.json` 除外、最大ファイル選択のテストを追加する。

### TEST-5: candidate query mode の境界条件

- failed / stale mode の retry window、max retries、disabled、force の境界を共通 query builder 化後に確認する。

## 確認済みテスト

```bash
poetry run pytest tests/unit_tests/assets/test_link_site_check_service.py tests/unit_tests/assets/test_link_screenshot_sync_service.py tests/integration_tests/assets/test_asset_media_routes.py tests/integration_tests/assets/test_asset_purge_service.py --no-cov -q
```

結果: 34 passed

```bash
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov -q
```

結果: 249 passed, 1 skipped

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
