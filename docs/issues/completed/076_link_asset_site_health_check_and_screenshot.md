# Issue: Link asset のサイト死活確認とスクリーンショット保存

## ステータス
- **作成日**: 2026-04-19
- **優先度**: 中
- **複雑度**: 中

---

## 問題説明

現状の `AssetItemLinkModel` は URL 文字列と `link_type` などのメタデータを保持するのみで、  
以下の機能を持たない:

1. **サイト死活確認**: リンク先の URL が現在も有効か（HTTP 疎通が取れるか）を把握する手段がない
2. **スクリーンショット保存**: ページの見た目をローカルファイルとして保持できない  
   - 外部サービスの埋め込みプレビューに頼るか、あるいは何も表示できない
3. **陳腐化検知**: 長期間確認していないリンクが増えても検知できない

YouTube asset が `thumbnail_url` (外部URL) と `thumbnail_storage_path` (ローカルファイル) を  
分離して管理し、定期タスクで同期する設計と同様のアプローチを Link asset に適用することで、  
ページプレビューの自前 delivery と死活管理が可能になる。

---

## 期待される動作

### 死活確認（Site Health Check）

- HTTP HEAD / GET リクエストでステータスコードを確認
- 確認結果を `site_check_status` として保存（`ok` / `redirect` / `error` / `timeout` / `unknown`）
- 最終確認日時 `site_checked_at` を記録
- 定期タスクで未確認・長期未確認のリンクを自動チェック

### スクリーンショット保存

- Playwright 等のヘッドレスブラウザでページをレンダリングしてスクリーンショットを取得
- 取得結果を `screenshot_storage_path` にローカルファイルとして保存
- 取得状況を `screenshot_sync_status` として管理（`none` / `synced` / `failed` / `manual`）
- 最終取得日時 `screenshot_synced_at` を記録
- 手動アップロード（`MANUAL` ステータス）による上書きをサポート
- 定期タスクで未取得・取得失敗のリンクを自動処理

---

## 設計方針

### モデル拡張（`AssetItemLinkModel`）

YouTube asset の `thumbnail_*` フィールド設計を参考に以下を追加:

```python
# --- Site Health Check ---
site_check_status: SiteCheckStatus = SiteCheckStatus.UNKNOWN
site_checked_at: Optional[datetime] = None
site_check_http_status: Optional[int] = None   # 最終 HTTP ステータスコード

# --- Screenshot ---
screenshot_storage_path: Optional[str] = None  # ローカルファイル相対パス
screenshot_synced_at: Optional[datetime] = None
screenshot_sync_status: ScreenshotSyncStatus = ScreenshotSyncStatus.NONE
```

**Enum 定義:**

```python
class SiteCheckStatus(str, Enum):
    UNKNOWN = "unknown"   # 未確認（初期値）
    OK = "ok"             # 200 系
    REDIRECT = "redirect" # 301/302 などのリダイレクト
    ERROR = "error"       # 4xx / 5xx
    TIMEOUT = "timeout"   # タイムアウト

class ScreenshotSyncStatus(str, Enum):
    NONE = "none"         # 未取得
    SYNCED = "synced"     # 取得済み
    FAILED = "failed"     # 取得失敗
    MANUAL = "manual"     # 手動アップロード
```

### Service 設計

YouTube の `YoutubeThumbnailSyncService` と同様に責務を分離:

- `LinkSiteCheckService` — 死活確認ロジック（HTTP request, status 更新）
- `LinkScreenshotSyncService` — スクリーンショット取得・保存ロジック（Playwright 利用）

#### `LinkSiteCheckService`

```python
def check_site(self, link_asset_id: int, *, force: bool = False) -> SiteCheckResult
def check_sites(
    self,
    *,
    mode: str = "unknown",   # "unknown" / "stale" / "error" / "all"
    asset_ids: list[int] | None = None,
    limit: int | None = None,
    force: bool = False,
) -> list[SiteCheckResult]
```

#### `LinkScreenshotSyncService`

```python
def sync_screenshot(self, link_asset_id: int, *, force: bool = False) -> ScreenshotSyncResult
def sync_screenshots(
    self,
    *,
    mode: str = "none",      # "none" / "failed" / "stale" / "all"
    asset_ids: list[int] | None = None,
    limit: int | None = None,
    force: bool = False,
) -> list[ScreenshotSyncResult]
```

### Task 設計

YouTube の `sync_youtube_thumbnails` タスクと同様の構造:

```python
# 手動実行 / API 経由起動
@task(track=True, api_enabled=True)
def check_link_sites(c, asset_ids=None, limit=None, mode="unknown", force=False)

@task(track=True, api_enabled=True)
def sync_link_screenshots(c, asset_ids=None, limit=None, mode="none", force=False)

# 定期実行（Arq cron）
@task(track=True, arq_cron={"hour": 3, "minute": 0})
def check_pending_link_sites(c)          # mode="unknown", limit=200

@task(track=True, arq_cron={"hour": 3, "minute": 30})
def check_stale_link_sites(c)            # mode="stale"

@task(track=True, arq_cron={"hour": 5, "minute": 0})
def sync_pending_link_screenshots(c)     # mode="none", limit=50

@task(track=True, arq_cron={"hour": 5, "minute": 30})
def sync_failed_link_screenshots(c)      # mode="failed"
```

### API エンドポイント

```
# スクリーンショット手動アップロード
PUT  /assets/links/{id}/screenshot     → screenshot_sync_status = MANUAL

# スクリーンショット削除
DELETE /assets/links/{id}/screenshot   → screenshot_storage_path = null, status = NONE
```

### Config 拡張（`AssetConfig`）

```python
# Site Check
site_check_timeout_seconds: int = 10
site_check_stale_after_hours: int = 24 * 7   # 7日

# Screenshot
screenshot_allowed_hosts: list[str] = []    # 空 = 全ホスト許可
screenshot_max_size_bytes: int = 10 * 1024 * 1024   # 10MB
screenshot_stale_after_hours: int = 24 * 30          # 30日
screenshot_viewport_width: int = 1280
screenshot_viewport_height: int = 800
screenshot_timeout_seconds: int = 30
```

---

## 依存関係・注意点

- **Playwright 依存**: スクリーンショット取得には `playwright` が必要。  
  オプション依存とし、設定で無効化できる設計が望ましい（`screenshot_enabled: bool = False`）。
- **ヘッドレスブラウザの実行環境**: CI / Docker 上で playwright が動くか確認が必要。
- **dead site のリカバリ**: 死活確認失敗のリンクをどう扱うか（soft delete 推奨 or 警告のみ）は consumer project の判断に委ねる。
- **スクリーンショットのファイルパス**: YouTube thumbnail と同様に `assets/screenshots/` 配下など保存先のルール設計が必要。

---

## 実装計画

1. `SiteCheckStatus` / `ScreenshotSyncStatus` Enum 追加
2. `AssetItemLinkModel` にフィールド追加 + Alembic migration
3. スキーマ（response schema）更新
4. `LinkSiteCheckService` 実装 + テスト
5. `LinkScreenshotSyncService` 実装 + テスト（Playwright mock）
6. Invoke タスク追加（手動 + Arq cron）
7. API エンドポイント追加（screenshot PUT / DELETE）
8. `AssetConfig` に設定項目追加
9. ガイド・テストドキュメント更新

---

## 完了基準

- [ ] `AssetItemLinkModel` に `site_check_*` / `screenshot_*` フィールドが追加されている
- [ ] `LinkSiteCheckService` で HTTP 疎通確認ができ、ステータスが保存される
- [ ] `LinkScreenshotSyncService` でページのスクリーンショットがローカルに保存される
- [ ] 定期実行タスクが Arq cron に登録されている
- [ ] 手動スクリーンショットアップロード / 削除 API が動作する
- [ ] 新機能にユニットテストが存在する
- [ ] `screenshot_enabled` フラグで機能を無効化できる

---

## 関連ドキュメント

- [YouTube Thumbnail Sync 実装 (Issue #065)](../completed/065_youtube_thumbnail_asset_sync.md) — 設計の参考
- [Assets Guide](../../guides/assets/README.md)
- [Testing Guide](../../guides/testing/README.md)
