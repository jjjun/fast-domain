# Issue: screenshot / youtube thumbnail への balanced fetch 適用

## ステータス

- **作成日**: 2026-04-24
- **完了日**: 2026-04-25
- **優先度**: 低
- **複雑度**: 低（issue 084 のパターンを横展開するのみ）
- **状態**: ✅ COMPLETED

## 背景

issue 084 にて `verify` と `link check` に `fetch_balanced` を適用した。
以下の2タスクは今回のスコープ外とし、本 issue として切り出した。

| タスク | 現在の cron 動作 | 対応 |
|--------|----------------|------|
| `assets.link.sync-screenshots` | `mode="new"` のみ | balanced に変更 |
| `assets.youtube.sync-thumbnails` | `mode="new"` のみ | balanced に変更 |

## 問題

現状、`sync-screenshots` と `sync-thumbnails` の cron 実行は新規アセットのみを処理する。
stale（再取得期限超過）の行は cron で自動処理されず、手動で `mode="stale"` を指定しなければ再取得されない。

issue 084 で整備した `fetch_balanced` と `*_balanced` サービスメソッドのパターンを
そのまま適用することで解消できる。

## 実装計画

### Phase 1: LinkScreenshotSyncService への適用

1. `LinkScreenshotSyncService` に `sync_screenshots_balanced(*, limit, force)` を追加する
   - `fetch_balanced(new_fn, stale_fn, limit)` を使い、`mode="new"` と `mode="stale"` を合成する
2. `link.py` に `_execute_sync_link_screenshots_balanced(*, limit, force)` を追加する
3. `sync_screenshots` タスクを balanced デフォルトに変更する
   - `asset_ids` 指定時は balanced をバイパスし、指定 ID をそのまま処理する
4. 関連テストを更新する

### Phase 2: YoutubeThumbnailSyncService への適用

5. `YoutubeThumbnailSyncService` に `sync_thumbnails_balanced(*, limit, force)` を追加する
6. `youtube.py` に `_execute_sync_youtube_thumbnails_balanced(*, limit, force)` を追加する
7. `sync_thumbnails` タスクを balanced デフォルトに変更する
   - `asset_ids` 指定時は balanced をバイパスする
8. 関連テストを更新する

## 参考実装（issue 084 の verify パターン）

```python
# サービス側
def verify_assets_balanced(self, *, limit: int, source: str = "scheduled"):
    from fast_domain.utils.fetch import fetch_balanced
    ids = fetch_balanced(
        new_fn=lambda n: self.list_candidate_ids(mode="new", limit=n),
        stale_fn=lambda n: self.list_candidate_ids(mode="stale", limit=n),
        limit=limit,
    )
    return [self.verify_asset(asset_id, source=source) for asset_id in ids]

# タスク側
def verify(c, asset_ids: str = None, limit: int = None):
    parsed_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None
    if parsed_ids:
        return _execute_verify_assets(parsed_ids, source="manual")
    return _execute_verify_assets_balanced(limit=limit or 100, source="manual")
```

## 完了基準

- [x] `sync_screenshots_balanced` が `LinkScreenshotSyncService` に追加される
- [x] `assets.link.sync-screenshots` が balanced モードで動作する
- [x] `sync_thumbnails_balanced` が `YoutubeThumbnailSyncService` に追加される
- [x] `assets.youtube.sync-thumbnails` が balanced モードで動作する
- [x] `asset_ids` 指定時は balanced が適用されない
- [x] 関連ユニットテストが通る（494 passed / 0 failed）

## 関連

- issue 084: `fetch_balanced` ユーティリティの追加・verify / link check への適用
- `src/fast_domain/utils/fetch.py`
- `src/fast_domain/assets/services/link_screenshot_sync_service.py`
- `src/fast_domain/assets/services/youtube_thumbnail_sync_service.py`
- `src/fast_domain/assets/tasks/assets/link.py`
- `src/fast_domain/assets/tasks/assets/youtube.py`

## 本 issue 完了後の検討事項

本 issue が完了した時点で、4サービス全てに balanced パターンが揃う。
その段階で、以下の抽象化を別 issue として検討する。

**共通インターフェース化**

現状、各サービスに `list_candidates(mode, limit)` + `process_one(item)` という
同じ形のメソッドが繰り返されている。これを `Protocol` または基底クラスとして定義し、
`execute_balanced_batch` のような汎用関数に渡せる設計にすることで、
将来サービスが増えた際の追加コストを下げられる。

```python
# イメージ
class BatchProcessable(Protocol):
    def list_candidates(self, mode: str, limit: int) -> list: ...
    def process_one(self, item) -> ProcessResult: ...

def execute_balanced_batch(service: BatchProcessable, *, limit: int) -> dict:
    items = fetch_balanced(
        new_fn=lambda n: service.list_candidates("new", n),
        stale_fn=lambda n: service.list_candidates("stale", n),
        limit=limit,
    )
    return summarize([service.process_one(item) for item in items])
```

ただし、各サービスの `return dict` の構造（`verified_count` / `ok_count` / `synced_count`）が
異なるため、設計の詰めが必要。現状の各 `_execute_*_balanced` は 15〜20 行程度と小さく、
抽象化の恩恵はサービス数が増えるほど大きくなる。

→ **本 issue 完了後に設計を相談し、必要であれば別 issue として切り出す。**
