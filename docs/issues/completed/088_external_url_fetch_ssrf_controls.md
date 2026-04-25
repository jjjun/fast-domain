# Issue 088: 外部 URL 取得処理の SSRF 対策を共通化する

## ステータス

- **作成日**: 2026-04-25
- **完了日**: 2026-04-25
- **優先度**: 高
- **複雑度**: 高

## 実装結果

- `src/fast_domain/assets/services/url_fetch_guard.py` を追加し、server-side external fetch の共通 guard を実装した
- 既定では DNS 解決後の IP が public/global でない URL を拒否するようにした
- redirect は自動追跡をやめ、hop ごとに guard を通すようにした
- `AssetConfig` に external fetch 用設定を追加した
  - `external_fetch_allow_private_networks`
  - `external_fetch_allowed_hosts`
  - `external_fetch_max_redirects`
  - `external_fetch_max_response_bytes`
- 以下の fetch 経路へ guard を適用した
  - Link metadata fetch
  - Sync image ingestion from URL
  - Link site health check
  - YouTube thumbnail sync
  - YouTube Data API metadata fetch
- `docs/guides/assets/configuration.md` に SSRF guard の設定と運用方針を追加した

## 検証

- `poetry run pytest tests/unit_tests/assets/test_url_fetch_guard.py tests/unit_tests/assets/test_sync_asset_ingestion_service.py tests/unit_tests/assets/test_link_site_check_service.py tests/unit_tests/assets/test_youtube_thumbnail_sync_service.py -q`
- `poetry run pytest tests/integration_tests/assets/test_asset_link_endpoint.py tests/integration_tests/assets/test_asset_crud_endpoints.py -q`
- `poetry run pytest tests/unit_tests/assets/test_url_fetch_guard.py tests/unit_tests/assets/test_sync_asset_ingestion_service.py tests/unit_tests/assets/test_link_site_check_service.py tests/unit_tests/assets/test_youtube_thumbnail_sync_service.py tests/integration_tests/assets/test_asset_link_endpoint.py tests/integration_tests/assets/test_asset_crud_endpoints.py -q`
- `git diff --check`

## 問題説明

assets の link / image ingestion / site check / YouTube metadata には、DB または API 入力由来の URL に対してサーバー側から HTTP request を送る処理がある。現状は `http` / `https` の形式確認に留まる箇所があり、private IP、localhost、metadata service、社内ネットワークへのアクセスを防ぐ共通制御がない。

確認した実装:

- `src/fast_domain/assets/strategies/link_strategy.py:160` で `follow_redirects=True` の `httpx.AsyncClient`
- `src/fast_domain/assets/strategies/link_strategy.py:161` で user-provided URL に `GET`
- `src/fast_domain/assets/services/sync_asset_ingestion_service.py:140` は scheme / netloc のみ検証
- `src/fast_domain/assets/services/sync_asset_ingestion_service.py:149` は `allow_redirects=True`
- `src/fast_domain/assets/services/link_site_check_service.py:93` は user-provided URL に `HEAD`
- `src/fast_domain/assets/strategies/youtube_strategy.py:169` は external API 取得で redirect を許可

`YoutubeThumbnailSyncService` には `thumbnail_allowed_hosts` があるが、redirect 後 host の再検証までは明確ではない。link / image ingestion / site check には同等の host / IP allow-deny 制御がない。

## 影響

- 管理者が登録した link URL や consumer project が投入した URL を経由して、サーバーから内部ネットワークへ request できる
- cloud metadata endpoint などへのアクセスが可能になる構成では credential leakage につながり得る
- redirect を使うと、初期 URL は外部ドメインでも最終到達先が private address になる可能性がある

## 期待される動作

URL fetch 系処理は、用途ごとの個別実装ではなく共通 guard を通す。

最低限:

- scheme は `http` / `https` のみに限定
- hostname 解決後の IP が private / loopback / link-local / multicast / unspecified なら拒否
- redirect 先も各 hop ごとに同じ検証を行う
- 必要なら `config.assets.allowed_fetch_hosts` / `blocked_fetch_networks` / `allow_private_fetch` のような明示設定を用意する
- response size と content-type の上限を fetch 層で統一する

## 実装計画

1. SSRF guard の仕様を `docs/guides/assets/` に追加する
2. URL 正規化 / DNS 解決 / IP range 判定 / redirect hop 検証を共通 helper に切り出す
3. `LinkStrategy`, `SyncAssetIngestionService`, `LinkSiteCheckService`, `YoutubeThumbnailSyncService` に適用する
4. private IP, localhost, redirect-to-private, oversized response のテストを追加する
5. consumer project が private URL を合法的に使う場合の opt-in 設定を明記する

## 完了基準

- 任意 URL fetch 処理が共通 guard を経由する
- `http://127.0.0.1`, `http://localhost`, RFC1918, link-local, metadata endpoint 相当が既定で拒否される
- redirect 先が拒否対象の場合も fetch されない
- 既存の YouTube thumbnail / public website link の正常系は維持される

## 関連ドキュメント

- [Assets Guide](../../guides/assets/README.md)
- [Assets Configuration](../../guides/assets/configuration.md)
- [Assets Testing](../../guides/testing/assets_testing.md)
