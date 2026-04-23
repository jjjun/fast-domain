# Proposal #003: link アセットのサイトヘルスチェック・スクリーンショット機能対応（mine-py 向け）

## Metadata

| Item | Value |
|------|---|
| ID | 003 |
| Target package | `mine-py` |
| Type | `migration / guide` |
| Status | `draft` |
| Created | 2026-04-19 |
| Updated | 2026-04-19 |

---

## Summary

`fast-domain` の link アセット (`AssetItemLinkModel`) に、サイトヘルスチェックと
スクリーンショット同期の機能を追加しました（issue #076）。

`asset_item_links` テーブルに 6 カラムが追加されており、`mine-py` 側では
**Alembic マイグレーションの実行** が必要です。

また、スクリーンショット機能を有効化する場合は、追加の依存インストールと
設定変更が必要です。本 proposal ではその内容を説明します。

---

## Background

link アセットはこれまで URL と基本メタデータのみを保持していました。
YouTube アセットが `ThumbnailSyncStatus` によってサムネイル同期状態を管理する仕組みを
参考に、link アセットにも以下の 2 機能を追加しました：

- **サイトヘルスチェック**: httpx を使った HTTP HEAD リクエストによる死活確認
- **スクリーンショット同期**: Playwright (Chromium) による画面キャプチャとストレージ保存

これらは fast-domain 内部で完結しますが、DB スキーマ変更・新依存・設定変更が
mine-py 側にも影響するため proposal として切り出しています。

---

## Current state and problem

### fast-domain 側の変更内容（コミット `3bcaeaf`）

#### モデル変更 (`asset_item_link.py`)

新しい enum:

```python
class SiteCheckStatus(str, Enum):
    UNKNOWN = "unknown"
    OK = "ok"
    REDIRECT = "redirect"
    ERROR = "error"
    TIMEOUT = "timeout"

class ScreenshotSyncStatus(str, Enum):
    NONE = "none"
    SYNCED = "synced"
    FAILED = "failed"
    MANUAL = "manual"
```

`AssetItemLinkModel` に追加された 6 カラム:

| カラム名 | 型 | デフォルト |
|---|---|---|
| `site_check_status` | `String(20)` | `"unknown"` |
| `site_checked_at` | `DateTime` | `NULL` |
| `site_check_http_status` | `Integer` | `NULL` |
| `screenshot_storage_path` | `String(512)` | `NULL` |
| `screenshot_synced_at` | `DateTime` | `NULL` |
| `screenshot_sync_status` | `String(20)` | `"none"` |

#### Alembic マイグレーション

revision: `i3d5f7b9c1e2`  
chain: `... → g1b3d5f7a9c2 → h2c4e6f8a0b3 → i3d5f7b9c1e2`

#### 新しい依存関係

`playwright ^1.40` が `pyproject.toml` に追加されています。

#### 新しい API エンドポイント

| Method | Path | 内容 |
|---|---|---|
| `GET` | `/media/assets/{item_id}/screenshot` | スクリーンショットファイルを返す |
| `PUT` | `/assets/links/{item_id}/screenshot` | 手動アップロード（`MANUAL` ステータス） |
| `DELETE` | `/assets/links/{item_id}/screenshot` | 削除・ステータスを `NONE` にリセット |

#### 新しい Invoke タスク

| タスク名 | 種別 | 実行タイミング |
|---|---|---|
| `assets.link.check-sites` | API callable / cron | 任意 / 毎日 03:00 |
| `assets.link.check-stale-sites` | cron | 毎日 03:30 |
| `assets.link.sync-screenshots` | API callable | 任意 |
| `assets.link.sync-pending-screenshots` | cron | 毎日 05:00 |
| `assets.link.sync-failed-screenshots` | cron | 毎日 05:30 |

#### レスポンススキーマの変更

`AssetItemLinkResponse` に以下フィールドが追加されました:

```python
site_check_status: SiteCheckStatus | None
site_checked_at: str | None
site_check_http_status: int | None
screenshot_content_url: str | None   # screenshot があれば /media/assets/{id}/screenshot
screenshot_sync_status: ScreenshotSyncStatus | None
```

---

## Proposed change

### mine-py 側で必要な対応

#### 1. 依存更新 (必須)

```bash
poetry update fast-domain
poetry install
```

#### 2. Alembic マイグレーション実行 (必須)

```bash
poetry run alembic upgrade head
```

`asset_item_links` テーブルに 6 カラムが追加されます。  
既存レコードには `site_check_status = 'unknown'`、`screenshot_sync_status = 'none'` が
`server_default` として設定されるため、データ損失はありません。

#### 3. Playwright のブラウザインストール (スクリーンショットを使う場合のみ)

```bash
poetry run playwright install chromium
poetry run playwright install-deps chromium  # Linux の場合
```

#### 4. スクリーンショット機能の有効化 (オプション)

`config_hook` で以下を設定すると有効になります:

```python
config.assets.screenshot_enabled = True
# 必要に応じて他のパラメータも調整
config.assets.screenshot_max_size_bytes = 10 * 1024 * 1024  # 10MB
config.assets.screenshot_stale_after_hours = 24 * 30         # 30日
config.assets.screenshot_viewport_width = 1280
config.assets.screenshot_viewport_height = 800
config.assets.screenshot_timeout_seconds = 30
```

デフォルトは `screenshot_enabled = False` のため、設定しない限りスクリーンショット同期は実行されません。

#### 5. サイトヘルスチェック設定 (オプション)

```python
config.assets.site_check_timeout_seconds = 10   # デフォルト
config.assets.site_check_stale_after_hours = 168  # デフォルト: 7日
```

### Non-goals

- mine-py 独自の link asset 表示 UI の変更（mine-py 側の判断に委ねる）
- Playwright 以外のスクリーンショットバックエンドの対応
- サイトチェック失敗時の通知機能

---

## Impact

### Impact on mine-py

- **DB マイグレーション必須**: `asset_item_links` テーブルへのカラム追加
- **API レスポンス変化**: `AssetItemLinkResponse` に新フィールドが追加されるが、
  既存フィールドの破壊的変更はなし（追加のみ）
- **cron タスク**: ARQ ワーカーが動いていれば自動的に登録される
  （`screenshot_enabled = False` のため screenshot cron は実質 no-op）
- **Playwright 依存**: `poetry install` 時にインストールされるが、
  ブラウザ本体は別途 `playwright install chromium` が必要

### Impact on fast-domain

- 本 proposal の内容はすでに実装・マイグレーション済み

---

## Migration or rollout notes

1. `asset_item_links` テーブルの既存レコードは `server_default` で自動補完されるため
   データ移行スクリプトは不要
2. スクリーンショット機能は `screenshot_enabled = False` がデフォルトなので、
   mine-py での対応前から safe に運用できる
3. ARQ ワーカーの再起動後に新しい cron タスクが有効になる

---

## Related files

- `fast-domain/src/fast_domain/assets/models/asset_item_link.py`
- `fast-domain/src/fast_domain/assets/config.py`
- `fast-domain/src/fast_domain/assets/services/link_site_check_service.py`
- `fast-domain/src/fast_domain/assets/services/link_screenshot_sync_service.py`
- `fast-domain/src/fast_domain/assets/api/routes.py`
- `fast-domain/src/fast_domain/assets/schemas/asset_item.py`
- `fast-domain/src/fast_domain/assets/serializers.py`
- `fast-domain/src/fast_domain/assets/tasks/assets/link.py`
- `fast-domain/alembic/versions/i3d5f7b9c1e2_add_link_site_check_and_screenshot_fields.py`
- `fast-domain/docs/issues/active/076_link_asset_site_health_check_and_screenshot.md`

---

## Discussion log

### 2026-04-19

- fast-domain 側の実装・マイグレーション完了（commit `3bcaeaf`）
- mine-py 向けに対応内容をまとめて本 proposal を作成
- mine-py 側で必要な最低限の対応は「依存更新 + alembic upgrade head」のみ
- スクリーンショット機能の有効化は mine-py の判断に委ねる

---
