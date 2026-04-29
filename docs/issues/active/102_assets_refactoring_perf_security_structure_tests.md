# Issue: assets 機能のリファクタリング — パフォーマンス・セキュリティ・構造化・テスト不足の棚卸し

## ステータス
- **作成日**: 2026-04-29
- **優先度**: 中〜高（セキュリティ項目は高、構造化は中）
- **複雑度**: 中
- **起点**: コードベース調査（YouTube download / Link screenshot を含む assets 全体）

## 概要

`src/fast_domain/assets/` を一通り走査した結果、以下4カテゴリで refactor 候補を確認した。
完了済の #067（assets BC/DUP/PERF）と重複しないよう、現行コードに残っている論点だけを記載する。

1. **PERF**: 不要な eager load・直列処理・毎回再生成しているリソース
2. **SEC**: SSRF / Path traversal / Cache-Control の不整合
3. **STRUCT**: 4 つの sync service / 4 つの media route / 4 つの upload handler に存在する同一構造の重複
4. **TEST**: yt-dlp ラッパー本体・Playwright resource guard・Cache-Control / path traversal の未検証

---

## PERF: パフォーマンス低下箇所

### PERF-1 `AssetItemModel` の detail relationship が全部 `lazy="selectin"`
- **ファイル**: `src/fast_domain/assets/models/asset_item.py`
- **概要**: `audio` / `image` / `video` / `youtube` / `link` の5本の relationship がすべて `lazy="selectin"`。`tags` も `selectin`。
  1件のアセットを fetch するだけで 5 本（+ tags）の `IN` クエリが走り、しかもアセットの `type` に対応する 1 本以外はすべて空結果。
  `/assets/items` (list) のように N 件返すフローでは selectin の本数が固定 5 本で済むとはいえ、実際には常に 4/5 が無駄になる。
- **影響範囲**: `read_asset_items` / `read_asset_item` / `serve_asset_media` / 各種 service の `get_by_id`。
- **対応方針案**:
  - detail relationship を `lazy="noload"` に変更し、各 service / serializer 側で `type` に応じて 1 本だけ joinedload する。
  - または `with_loader_criteria` を使って `type` 一致のときだけ load する。
  - serializer は `asset.type` を見て分岐済みなので、loader を type-aware にする実装は素直に書ける。

### PERF-2 sync 系バッチ service が全件直列処理
- **ファイル**:
  - `src/fast_domain/assets/services/youtube_thumbnail_sync_service.py`
  - `src/fast_domain/assets/services/link_site_check_service.py`
  - `src/fast_domain/assets/services/link_screenshot_sync_service.py`
  - `src/fast_domain/assets/services/youtube_download_service.py`
- **概要**: `sync_thumbnails` / `check_sites` / `sync_screenshots` / `download_assets` のいずれも `[self._process_one(item) for item in candidates]` の純粋直列。
  `httpx` / `requests` / Playwright / `yt-dlp` のいずれもネットワーク I/O 主体なので、cron ジョブは候補数に直線スケールする。
- **対応方針案**:
  - thumbnail / site_check は I/O bound なので `concurrent.futures.ThreadPoolExecutor` で 4〜8 並列を上限に。
  - screenshot は browser launch コストが大きいので「browser を1度起動 → page を逐次再利用」または「context を並列化」で見直す（PERF-3 と同じ）。
  - yt-dlp は CPU/ネットワーク両方重いので並列化は worker concurrency 側で制御。直列維持で良いが、ジョブ単位の `limit` 既定値の見直しは検討。

### PERF-3 `LinkScreenshotSyncService._capture_screenshot` がアセット毎に Playwright を起動
- **ファイル**: `src/fast_domain/assets/services/link_screenshot_sync_service.py:233-280`
- **概要**: 1 link = 1 回 `sync_playwright()` → `chromium.launch` → `browser.close()`。Chromium の起動は数百ms〜数秒かかる重い処理で、cron で 50〜100 件回すと起動コストが支配的になる。
- **対応方針案**: `sync_screenshots` 側で 1 度だけ browser を起動し、各 link は `new_context` だけ作って共有する。失敗したコンテキストは破棄して次の link は新しい context を作る（browser 自体は使い回す）。

### PERF-4 候補クエリで使わない `joinedload(asset_item)` が常に走っている
- **ファイル**:
  - `youtube_thumbnail_sync_service.py:_query_sync_candidates / _query_by_asset_ids`
  - `link_screenshot_sync_service.py:_query_sync_candidates / _query_by_asset_ids`
  - `link_site_check_service.py:_query_check_candidates / _query_by_asset_ids`
  - `youtube_download_service.py:_query_download_candidates / _query_by_asset_ids`
- **概要**: いずれも `joinedload(<DetailModel>.asset_item)` を付けて detail を fetch している。
  しかし service の処理本体は detail カラム（`download_status` など）しか触っていない。`asset_item` の参照は `link.asset_item.something` のような形では使われていない。
- **対応方針案**: `joinedload` を外す。必要になった箇所だけ明示的に load するか、PERF-1 と合わせて type-aware loader に統合する。

---

## SEC: セキュリティ

### SEC-1 `validate_external_fetch_url` と実際の HTTP 接続の間に DNS rebinding 窓がある
- **ファイル**: `src/fast_domain/assets/services/url_fetch_guard.py`
- **概要**: `_ensure_public_host` は `socket.getaddrinfo` で DNS を引いて IP の private/global を確認するが、その後の `httpx.Client` / `requests.Session.get` / Playwright `page.goto` は **DNS を引き直す**。
  validation 時は public IP を返し、実 fetch 時は `127.0.0.1` を返すような可変 DNS を作れば SSRF が成立する（古典的な DNS rebinding）。
  redirect ガードや `external_fetch_allowed_hosts` allowlist を使う運用なら穴は塞げるが、デフォルトでは穴がある。
- **対応方針案**:
  - 検証時に解決した IP を pin して接続する（`httpx` の場合 `transport=httpx.HTTPTransport(local_address=...)` ではなく、`httpcore` の `socket_options` か、`requests` の `HTTPAdapter` カスタム resolver で IP 直結 + `Host` ヘッダ）。
  - もしくは「接続層で DNS 解決した IP も再検証」する hook を入れる。
  - 短期対応として、ドキュメントで `external_fetch_allowed_hosts` を明示的に設定するよう本番ガイドに反映する（現状 `production.md` に記載があるか要確認）。

### SEC-2 `AssetPurgeService._delete_single_file` が `upload_root` 外のパスを拒否しない
- **ファイル**: `src/fast_domain/assets/services/asset_purge_service.py:141-154`
- **概要**: `storage_path` が絶対パス、または `..` を含む相対パスだった場合、`Path(storage_path)` がそのまま `unlink` される。
  `storage_path` は通常 fast-domain 自身が生成する内部値なので即座の悪用は難しいが、defense-in-depth として `upload_root` 配下に閉じている検証が無いのは弱い。
- **対応方針案**: `routes.py:_resolve_and_validate_file_path` と同じく、`full_path.resolve().relative_to(upload_root.resolve())` を通してから `unlink` する。

### SEC-3 `serve_asset_thumbnail` と `serve_asset_screenshot` が常に `Cache-Control: public`
- **ファイル**: `src/fast_domain/assets/api/routes.py:213-217 / 315-319`
- **概要**: visibility が `authenticated` / `admin` のときも `Cache-Control: public, max-age=3600` が返る。共有プロキシ・CDN・ブラウザ間共有キャッシュに保存され得る。
  なお `_serve_youtube_download_file`（241-243）は `private` を返しており、ここだけ整合していない。
- **対応方針案**: `serve_asset_media` / `serve_asset_thumbnail` / `serve_asset_screenshot` のいずれも、`asset.visibility == AssetVisibility.PUBLIC` のときだけ `public` にし、それ以外は `private, no-store` または `private, max-age=0` にする。共通ヘルパに切り出す。

### SEC-4 `LinkSiteCheckService._fetch_status` の例外で URL が含まれた `str(exc)` を保存している
- **ファイル**: `src/fast_domain/assets/services/link_site_check_service.py:98-112`
- **概要**: `httpx` の例外は内部で URL を含む文字列を持つ場合があり、`SiteCheckResult.message=str(exc)` がそのままレスポンスに乗る。今回は admin 専用 API なので機微情報の流出にはならないが、内部 URL の SSRF 検知などに使われた場合は痕跡が露出する。
- **対応方針案**: 例外のメッセージは類別化（`"connection_error"`, `"dns_error"` など）し、生 URL を含む文字列を直接持ち回さない。priority は低い。

---

## STRUCT: 構造化されていない部分

### STRUCT-1 4 つの sync service が同一テンプレートの重複実装
- **概要**: `LinkScreenshotSyncService` / `LinkSiteCheckService` / `YoutubeThumbnailSyncService` / `YoutubeDownloadService` が以下のテンプレートを揃って実装している。
  - `_process_one(item, *, force)` 内の `try ... commit / except ... rollback / mark_retry_failure / commit / except: rollback` のネスト
  - `_query_*_candidates` の `mode in {new, failed, stale, all}` 分岐 + `apply_failed_retry_filters`
  - `_query_by_asset_ids` の `joinedload(asset_item).filter(in_(asset_ids)).all()`
  - 単体 `sync_*(asset_id)` から detail-by-id を解決して `_process_*_model` に流す boilerplate
- **対応方針案**:
  - 既存の `BalancedBatchMixin[T, R]` を発展させて `RetryableAssetSyncMixin` を作り、`_process_one` の retry/commit/rollback テンプレートを 1 箇所に集約。
  - `_query_*_candidates` の mode 分岐は dataclass 化された `RetryableModeQueryBuilder` に切り出し、`status_column` / `attempted_at_column` / `retry_count_column` / `disabled_at_column` / `stale_after_hours` を渡せば共通化できる。
- **メリット**: `mode == "stale"` の意味が service ごとに微妙にずれている（thumbnail は `synced_at`、site_check は `site_checked_at` のみ）等の差を一覧化できる。

### STRUCT-2 ファイル保存ロジックの三重定義
- **ファイル**:
  - `youtube_thumbnail_sync_service.py:_save_thumbnail`
  - `link_screenshot_sync_service.py:_save_screenshot`
  - `youtube_download_service.py:_store_one`
- **概要**: 「既存の `*_storage_path` があれば上書き、なければ `generate_safe_filename` + `resolve_upload_group_path` で新規パスを作る」を3ヶ所で書き直している。
- **対応方針案**: `assets.services.storage_helpers.save_or_overwrite_asset_file(*, existing_path, upload_root, group, kind, filename, content)` に切り出す。

### STRUCT-3 routes.py の upload / delete handler の重複
- **ファイル**: `src/fast_domain/assets/api/routes.py`
- **概要**:
  - `upload_youtube_thumbnail` (559-614) と `upload_link_screenshot` (666-718) は手順がほぼ同じ:
    1. asset 取得 + 型/紐付け検証
    2. `await file.read()` と `validate_image_bytes`
    3. 旧ファイル `try: delete_file ... except: pass`
    4. 拡張子マップ → `file_upload_service.upload_file` → storage_path / status / synced_at 更新
    5. `commit + refresh + serialize`
  - `delete_youtube_thumbnail` (617-642) と `delete_link_screenshot` (721-746) も同型。
- **対応方針案**: 「ファイル付き sub-resource を持つ asset 用の汎用 upload/delete ヘルパ」を切り出す。`storage_path_attr` / `sync_status_attr` / `synced_at_attr` / `manual_status_value` を引数に取れば 4 ハンドラを 2 関数で実装できる。

### STRUCT-4 media 配信ハンドラの asset 取得 + visibility check + path 解決の重複
- **ファイル**: `src/fast_domain/assets/api/routes.py:135-171, 196-217, 220-295, 298-319`
- **概要**: `_resolve_and_validate_file_path` だけは抽出済だが、その手前の「`AssetItemService.get_asset_by_id` → 型一致確認 → `_ensure_asset_media_access` → storage_path 抽出」も 4 ハンドラで繰り返されている。
- **対応方針案**: `resolve_asset_media(asset_id, *, expected_type, storage_path_attr)` のような共通ヘルパに集約。SEC-3 の Cache-Control 修正と同時に行うのが妥当。

### STRUCT-5 関数内 `import` の散在
- **ファイル**: `src/fast_domain/assets/api/routes.py`（591, 597, 631, 696, 701, 735 行）と `youtube_download_service.py:401`、`youtube_thumbnail_sync_service.py:362`、`link_screenshot_sync_service.py:310`
- **概要**: `from fast_domain.files import file_upload_service` が関数内で都度 import されている。`from datetime import datetime, timezone` も routes.py 内 2 箇所で関数内 import。
- **対応方針案**: 循環参照ではないことを確認した上でモジュール先頭に集約する。本当に循環参照があるなら、その理由を docstring にコメントとして残す。

### STRUCT-6 `assets.youtube.download_failed` タスクに `arq_cron` が無い
- **ファイル**: `src/fast_domain/assets/tasks/assets/youtube.py:189`
- **概要**: `sync_thumbnails_failed` / `check_sites_failed` / `sync_screenshots_failed` には `arq_cron` が設定されているが、`download_failed` のみ無い。
  `download` 本体（new モード）の cron も無いため、現状 YouTube download は **管理者が手動で invoke する以外、自動実行されない**。仕様として意図したのか、未実装なのか不明。
- **対応方針案**:
  - 仕様確認が先。docs/guides/assets を見る限り「opt-in」で `youtube_download_enabled=True` のときに使われる前提なので、cron 化が必要な機能かどうかを issue で議論。
  - 必要であれば `arq_cron={"hour": ..., "minute": ...}` を追加し、`failed` リトライも cron 化。
  - 不要なら docs にも「cron は無い、手動 invoke のみ」と明記する。

---

## TEST: テスト不足

### TEST-1 `YoutubeDlpDownloadClient` の本体に単体テストが無い
- **ファイル**: `src/fast_domain/assets/services/youtube_download_service.py:63-186`
- **概要**: 統合テスト（`tests/integration_tests/assets/test_youtube_download_service.py`）は `FakeDownloadClient` を使うので、実 wrapper である `YoutubeDlpDownloadClient` の挙動（`_run_audio` / `_run_single` / `_run_and_find_output` の subprocess 呼び出し、`FileNotFoundError` / `TimeoutExpired` / `CalledProcessError` のメッセージ整形、`temp_dir.glob` の候補から `.part` / `.json` を除外、最大ファイル選択）が未検証。
- **対応方針案**:
  - `subprocess.run` を `unittest.mock.patch` で差し替えた unit test を追加。
  - 一時ディレクトリに偽の `prefix.mp4` / `prefix.part` を置いて `_run_and_find_output` の戻り値を assert。

### TEST-2 Playwright `guard_route` のリソース型ブロックが未検証
- **ファイル**: `src/fast_domain/assets/services/link_screenshot_sync_service.py:263-273`
- **概要**: URL guard はテストされている（`test_url_fetch_guard.py`）が、`screenshot_blocked_resource_types`（既定 `["media", "font"]`）が実際に Playwright route で abort されるかは実装と config に依存。
- **対応方針案**: `route` / `request` を `Mock` で代用し、`_should_allow_screenshot_request` を独立関数に切り出して unit test。

### TEST-3 media 配信エンドポイントの `Cache-Control` ヘッダが未検証
- **概要**: SEC-3 の修正をする際、`visibility=public/authenticated/admin` に応じて期待ヘッダが返ることを保証するテストが必要。現状は `tests/integration_tests/assets/test_asset_media_routes.py` がレスポンス body の検証は持つが、Cache-Control は未確認（要確認）。
- **対応方針案**: SEC-3 の修正と同時にテストを追加する。

### TEST-4 `AssetPurgeService._delete_single_file` の path traversal 防御が未検証
- **概要**: SEC-2 の修正と同時に「`upload_root` 外の絶対パスを `storage_path` に渡しても削除されない」ことを assert するユニットテストを追加する。

### TEST-5 `_query_*_candidates` の mode 分岐網羅が薄い
- **概要**: `failed` / `stale` mode は失敗 retry policy / 時刻 cutoff の境界条件があるが、`tests/integration_tests/assets/test_asset_failed_retry_policy.py` は asset_item レベルの検証のみで、`_query_sync_candidates` の `stale_hours` / `synced_at` / `screenshot_disabled_at` の組み合わせを link / youtube_thumbnail / link_screenshot ごとに通したテストが揃っていない。
- **対応方針案**: STRUCT-1 で共通化する `RetryableModeQueryBuilder` の単体テストを書けば 4 service 分まとめてカバーできる。

---

## 推奨対応順

1. **SEC-3**（Cache-Control 整合）と **SEC-2**（purge path validation）— 単純で影響範囲が小さく、defense-in-depth に資する。
2. **STRUCT-3 / STRUCT-4**（routes.py の重複削減）— SEC-3 の修正で触る範囲なので合流させる。
3. **PERF-3**（Playwright browser 再利用）— 運用上の体感改善が大きい。
4. **STRUCT-1**（4 sync service の共通基盤化）— PERF-2/4 / TEST-5 の前提になるので、ここを揃えると以降の改善が楽。
5. **PERF-1**（detail relationship の lazy strategy 見直し）— 影響範囲が広いので最後。serializer / `serve_asset_*` の挙動を保ったまま loader を入れ替える PoC を先に。
6. **SEC-1**（DNS rebinding）— SSRF を本気で塞ぐなら httpx / requests 双方の transport 差し替えが必要で工数大。短期は allowlist 運用の徹底＋本番ガイドの明文化で受ける。
7. **STRUCT-6**（`download_failed` の cron 仕様確認）— 仕様判断のみなので議論先行。

## 完了基準

- 上記カテゴリのうち、対応する論点ごとに sub-issue または PR を発行し、それぞれの test 追加を含めてマージされた状態。
- すべて一括対応する必要は無く、優先順 1〜2 の SEC + STRUCT を最優先で進めること。

## 関連ドキュメント / issue

- [Assets Guide](../../guides/assets/README.md)
- [Assets Configuration](../../guides/assets/configuration.md)
- [Assets Testing Guide](../../guides/testing/assets_testing.md)
- [#067: assets 機能のリファクタリング (BC/DUP/PERF)](../completed/067_assets_refactoring_backward_compat_duplicate_performance.md)
- [#088: external_url_fetch_ssrf_controls](../completed/088_external_url_fetch_ssrf_controls.md)
- [#089: playwright_screenshot_sandbox_and_limits](../completed/089_playwright_screenshot_sandbox_and_limits.md)
- [#090: upload_and_image_processing_dos_limits](../completed/090_upload_and_image_processing_dos_limits.md)
- [#093: asset_failed_retry_policy](../completed/093_asset_failed_retry_policy.md)
