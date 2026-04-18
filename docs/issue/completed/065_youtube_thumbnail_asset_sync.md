# Issue: YouTube asset の thumbnail ファイル保存と手動切り替え機能

## ステータス
- **作成日**: 2026-04-17
- **優先度**: 中
- **複雑度**: 中
- **提案元**: mine-py (`docs/proposals/fast_domain_youtube_asset_thumbnail_sync.md`)

## 問題説明

現状の `AssetItemYoutubeModel` は `thumbnail_url` を外部 URL 文字列として保持するのみ。

これにより以下の課題がある:

1. YouTube 側で thumbnail が利用不可になった場合のリカバリ手段がない
2. サムネイルが存在しない動画や、表示されない動画に対して手動でサムネイルを差し替える手段がない
3. thumbnail の media delivery を自前で行えない（外部 URL に依存）
4. consumer project ごとに独自の thumbnail ingest 実装が必要になる

## 設計方針

thumbnail は **独立した image asset にせず**、youtube asset が直接ファイルとして保持する。

理由:
- thumbnail は youtube asset の付属情報であり、独立した asset ではない
- asset 同士が関連する設計はアセット間の FK 管理・削除連動・cleanup hook が複雑化する
- thumbnail が asset 一覧に混在しないため、管理画面がクリーンに保たれる
- youtube asset の削除時にファイルも一緒に消えるため、ライフサイクルが単純

## 現状整理

### model

- `AssetItemYoutubeModel` のフィールド: `video_id`, `youtube_url`, `channel_name`, `duration_ms`, `thumbnail_url`
- `thumbnail_url` は作成時に YouTube API または fallback URL から取得した外部 URL 文字列のみ
- ファイル保存の仕組みはない

### 作成フロー

- `youtube_strategy.py` が YouTube Data API v3 で metadata を取得
- API key なし時は `https://img.youtube.com/vi/{video_id}/maxresdefault.jpg` にフォールバック
- `content_url` は常に `null`（ファイル配信なし）

### ファイル保存パターン（既存 audio/video/image）

- `AssetItemModel.storage_path` に相対パスを保存（例: `assets/general/assets_general_20250101_120000_uuid.jpg`）
- `FileConfig.resolve_storage_path()` でフルパスに変換
- `GET /media/assets/{id}` で visibility チェック付きの FileResponse を返す

## 期待される動作

### 1. thumbnail ファイルの保存

- youtube asset 作成時は `thumbnail_url`（外部 URL）のみ保存し、画像ダウンロードは行わない
- 定期実行の sync task で `thumbnail_url` から画像を取得し、ローカルファイルとして保存する
- `AssetItemYoutubeModel` に以下を追加:
  - `thumbnail_storage_path: Mapped[str | None]` — ファイルの相対パス
  - `thumbnail_synced_at: Mapped[datetime | None]` — 最終同期日時
  - `thumbnail_sync_status: Mapped[str]` — 同期状態（default: `"none"`）
- 既存の `thumbnail_url` フィールドは外部 URL として維持する（後方互換）

### 2. thumbnail の media delivery

- `GET /media/assets/{youtube_asset_id}/thumbnail` で thumbnail ファイルを配信する
- visibility は親の youtube asset の visibility に従う
- `thumbnail_storage_path` が空の場合は 404

### 3. thumbnail の手動切り替え

- `PUT /assets/youtubes/{id}/thumbnail` でファイルアップロードにより thumbnail を差し替える
  - `thumbnail_storage_path` を更新
  - `thumbnail_sync_status` を `"manual"` に設定
  - 許可する画像形式: JPEG / PNG / WebP
  - 最大ファイルサイズ: FileConfig 準拠
  - 画像バリデーション: PIL で open 可能であることを検証
- `DELETE /assets/youtubes/{id}/thumbnail` で thumbnail ファイルを削除
  - `thumbnail_storage_path` を null に戻す
  - `thumbnail_sync_status` を `"none"` に戻す
  - ファイルも物理削除する
- YouTube にサムネイルが存在しない / 表示されない動画への対応手段とする

### 4. thumbnail sync service

- `YoutubeThumbnailSyncService` を新設する
- `sync_thumbnail(youtube_asset_id, *, force=False)` で個別 sync
  - `thumbnail_url` から画像をダウンロードし、ローカルに保存
  - `thumbnail_sync_status == "manual"` の場合、`force=True` でない限り skip
- re-sync 時は既存パスに上書きする（ファイル名を変えない。孤立ファイル防止）
- ダウンロード時の安全対策:
  - ホスト制限: `config.assets.thumbnail_allowed_hosts` で設定（デフォルト: `["img.youtube.com", "i.ytimg.com"]`）
  - サイズ上限: `config.assets.thumbnail_max_size_bytes` で設定（デフォルト: `5 * 1024 * 1024`）
  - Content-Type 検証: `image/*` のみ受け入れ
- fallback URL の 404 対応: `maxresdefault` → `hqdefault` → `mqdefault` の順にフォールバック。すべて失敗なら `status=failed`

### 5. thumbnail sync task

- `sync_youtube_thumbnails(mode="none"|"stale"|"failed"|"all"|"asset_ids", limit=None, force=False)` を Invoke task として提供する
- 既存の verify task パターン（`pending` / `stale` / `all`）に倣う
- 定期実行で `mode="none"` の未同期 asset を処理する（初回 sync）
- `mode="stale"` で一定期間経過した asset を再同期する（閾値: `config.assets.thumbnail_stale_after_hours`）
- `mode="failed"` で失敗した asset をリトライする

### 6. serializer 拡張

- 既存の `thumbnail_url` はそのまま維持（外部 URL）
- 追加フィールド: `thumbnail_content_url`
  - `thumbnail_storage_path` がある場合: `/media/assets/{id}/thumbnail`
  - ない場合: `null`

### 7. API key なし運用の互換

- thumbnail 取得失敗時も youtube asset 自体の作成は成功とする
- `thumbnail_sync_status` で sync 成否を別管理する
- fallback `thumbnail_url` だけで youtube asset を作成できる

## 実装計画

### Phase 1: model 拡張

1. `AssetItemYoutubeModel` に以下を追加:
   - `thumbnail_storage_path: Mapped[str | None]`
   - `thumbnail_synced_at: Mapped[datetime | None]`
   - `thumbnail_sync_status: Mapped[str]` (default: `"none"`)
2. Alembic migration 作成

### Phase 2: thumbnail sync service

1. `YoutubeThumbnailSyncService` を新設
   - `thumbnail_url` から画像をダウンロード（ホスト制限・サイズ上限・Content-Type 検証付き）
   - フォールバック: `maxresdefault` → `hqdefault` → `mqdefault`
   - ファイルを `assets/{group}/yt_thumb_{video_id}_{timestamp}_{uuid}.jpg` に保存
   - re-sync 時は既存パスに上書き
   - youtube model の `thumbnail_storage_path` / `thumbnail_synced_at` / `thumbnail_sync_status` を更新
   - `force=False` 時は `manual` status を skip

### Phase 3: media delivery endpoint

1. `GET /media/assets/{item_id}/thumbnail` を追加
   - youtube asset の visibility に従う
   - `thumbnail_storage_path` を解決して FileResponse を返す

### Phase 4: 手動切り替え endpoint

1. `PUT /assets/youtubes/{id}/thumbnail` でファイルアップロード
   - 旧ファイルがあれば物理削除してから新ファイルを保存
   - `thumbnail_sync_status` を `"manual"` に設定
2. `DELETE /assets/youtubes/{id}/thumbnail` でファイル削除
   - `thumbnail_storage_path` を null に戻す
   - `thumbnail_sync_status` を `"none"` に戻す

### Phase 5: task / serializer

1. Invoke task `sync_youtube_thumbnails` を追加
2. serializer に `thumbnail_content_url` を追加
3. 既存の `thumbnail_url` は維持（後方互換）

### Phase 6: AssetConfig 拡張

`AssetConfig` に以下のフィールドを追加する。consumer project は config_hook で上書き可能。

```python
@dataclass
class AssetConfig:
    # ... 既存フィールド ...

    # thumbnail download security
    thumbnail_allowed_hosts: list[str] = field(
        default_factory=lambda: ["img.youtube.com", "i.ytimg.com"]
    )
    thumbnail_max_size_bytes: int = field(default=5 * 1024 * 1024)  # 5MB

    # thumbnail sync timing
    thumbnail_stale_after_hours: int = field(default=24 * 30)  # 30 days

    # thumbnail upload validation
    thumbnail_allowed_formats: list[str] = field(
        default_factory=lambda: ["JPEG", "PNG", "WEBP"]
    )
```

consumer project の config_hook 例:

```python
def hook_config(config):
    # カスタムホストを追加
    config.assets.thumbnail_allowed_hosts.append("custom-cdn.example.com")
    # サイズ上限を変更
    config.assets.thumbnail_max_size_bytes = 10 * 1024 * 1024
    # stale 判定を 7 日に変更
    config.assets.thumbnail_stale_after_hours = 24 * 7
    return config
```

### Phase 7: テスト

1. model migration テスト
2. sync service の unit test（API key あり / なし / 手動設定時の skip）
3. 手動切り替え endpoint の integration test
4. media delivery endpoint のテスト（visibility チェック含む）
5. serializer の投影テスト

## 設計判断（確認済み）

### 確認事項

| 論点 | 決定 |
|------|------|
| thumbnail の保存方式 | 独立 asset にせず、youtube asset がファイルとして直接保持する |
| 作成時の thumbnail sync | 作成時はダウンロードしない。定期 sync task で非同期に取得する |
| 手動切り替えの入力 | endpoint でのファイルアップロード（JPEG/PNG/WebP、PIL バリデーション付き） |
| 削除時の挙動 | youtube asset の削除時に thumbnail ファイルも連動削除 |
| thumbnail_url フィールド | 外部 URL として初回取得値を維持。ローカル配信は `thumbnail_content_url` を使う |
| ダウンロードセキュリティ | ホスト許可リスト・サイズ上限・Content-Type 検証 |
| fallback URL の 404 | `maxresdefault` → `hqdefault` → `mqdefault` の順にフォールバック |
| re-sync のファイル管理 | 既存パスに上書き（孤立ファイル防止） |
| purge 時の thumbnail | `AssetPurgeService` に youtube thumbnail のファイル削除を追加する |

### thumbnail を独立 asset にしない理由

- thumbnail は youtube asset の付属データであり、独立した asset ではない
- asset 間の FK 参照は削除連動・cleanup hook・一覧混在など設計が複雑化する
- youtube asset のライフサイクルに thumbnail を含めることで管理が単純化する

### ライフサイクル

| 操作 | thumbnail の挙動 |
|------|-----------------|
| youtube asset 作成 | `thumbnail_url` を保存。画像ダウンロードは行わない（`status="none"`） |
| thumbnail sync task | `"none"` / `"stale"` / `"failed"` を対象に `thumbnail_url` から取得・保存 |
| youtube asset soft delete | ファイルは残す（restore 時に再利用可能） |
| youtube asset purge | ファイルを物理削除 |
| 手動アップロード (PUT) | 旧ファイルを置き換え、status を `"manual"` に |
| 手動削除 (DELETE) | ファイルを物理削除、status を `"none"` に |
| re-sync (task) | `"manual"` 以外を対象に `thumbnail_url` から再取得 |

### thumbnail_sync_status の値

| 値 | 意味 |
|---|---|
| `none` | 未同期（初期状態 / 手動削除後） |
| `synced` | 自動同期済み |
| `failed` | 同期失敗（URL からの取得に失敗） |
| `manual` | 手動アップロード済み（auto-sync で上書きしない） |

## スコープ外

- consumer project 側の relation semantics
- YouTube channel icon / banner
- YouTube channel crawl / playlist crawl
- domain-specific status（`youtube_status`, `series_title` など）
- generic asset relation table

## 完了基準

- [ ] model に `thumbnail_storage_path` / `thumbnail_synced_at` / `thumbnail_sync_status` が追加されている
- [ ] Alembic migration が作成されている
- [ ] `YoutubeThumbnailSyncService` が動作する
- [ ] `GET /media/assets/{id}/thumbnail` で thumbnail が配信される
- [ ] 手動 thumbnail アップロード・削除 endpoint が動作する（画像バリデーション付き）
- [ ] `sync_youtube_thumbnails` Invoke task が動作する（定期実行対応）
- [ ] `AssetPurgeService` が youtube thumbnail ファイルも削除する
- [ ] serializer が `thumbnail_content_url` を返す
- [ ] 既存の `thumbnail_url` が後方互換で維持されている
- [ ] `manual` status の asset が auto-sync で上書きされない
- [ ] ダウンロード時のセキュリティ対策（ホスト制限・サイズ上限・Content-Type 検証）が実装されている
- [ ] テストが通過する
- [ ] assets guide が更新されている

## 関連ドキュメント

- [Assets Guide](../../guides/assets/README.md)
- [Testing Guide](../../guides/testing/README.md)
- [Feature Declaration Guide](../../guides/feature/feature_declaration_guide.md)
- mine-py 提案: `docs/proposals/fast_domain_youtube_asset_thumbnail_sync.md`
