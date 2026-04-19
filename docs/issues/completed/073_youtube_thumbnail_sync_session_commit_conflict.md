# Issue #073: assets タスクのセッション/トランザクション競合（複数サービス）

## ステータス

- **作成日**: 2026-04-18
- **優先度**: 高
- **複雑度**: 低

---

## 問題説明

`assets.*` タスクのうち、サービス層で per-item コミットを持つものが、タスク層の `get_reusable_sync_transaction()` と組み合わさることで、複数アイテム処理の2件目以降で以下のエラーが発生しタスクが失敗する。

```
sqlalchemy.exc.InvalidRequestError: Can't operate on closed transaction inside context manager.
Please complete the context manager before emitting further commands.
```

---

## 根本原因

タスク層とサービス層のセッション管理設計が矛盾している。

### タスク層（`assets/tasks/assets.py`）

```python
with get_reusable_sync_transaction() as session:
    service = SomeService(session=session)
    results = service.do_something_for_many(...)
```

`get_reusable_sync_transaction()` は内部で `_db_manager.get_sync_transaction()` を呼ぶ。これは実装上 `with session.begin(): yield session` であり、**ブロック全体で1つのトランザクションを維持する**設計。

### サービス層（各サービス）

per-item コミットを持つサービスでは、`session.begin()` コンテキスト内で `session.commit()` を呼ぶためその時点でトランザクションが終了する。その後のループ次アイテムで遅延ロード（lazy load）が発生した瞬間、閉じたトランザクション上での操作として `InvalidRequestError` になる。

---

## 影響範囲

調査の結果、以下の3サービスが同じ問題を持つ。`AssetVerificationService` はサービス内でコミットしないため安全。

| タスク | サービス | 問題 |
|---|---|---|
| `assets.sync-youtube-thumbnails` | `YoutubeThumbnailSyncService._sync_thumbnail_model()` | **対象** |
| `assets.sync-pending-youtube-thumbnails` | 同上 | **対象** |
| `assets.sync-failed-youtube-thumbnails` | 同上 | **対象** |
| `assets.purge-assets` | `AssetPurgeService.purge_asset()` | **対象** |
| `assets.restore-assets` | `AssetRestoreService.restore_asset()` | **対象** |
| `assets.verify-assets` | `AssetVerificationService` | 安全（コミットなし） |
| `assets.verify-failed-assets` | 同上 | 安全 |
| `assets.verify-stale-assets` | 同上 | 安全 |

### 各サービスの問題箇所

**YoutubeThumbnailSyncService**（`youtube_thumbnail_sync_service.py`）:
```python
def _sync_thumbnail_model(self, youtube, *, force=False):
    self.session.commit()   # 成功 / 失敗 / エラー処理の各パスで呼ばれる
```

**AssetPurgeService**（`asset_purge_service.py`）:
```python
def purge_asset(self, asset_id):
    self.session.delete(asset)
    self.session.commit()   # ← 1件目でトランザクション終了
```

**AssetRestoreService**（`asset_restore_service.py`）:
```python
def restore_asset(self, asset_id):
    asset.restore()
    self.session.commit()   # ← 1件目でトランザクション終了
```

---

## 期待される動作

複数アイテムが対象の場合も全件処理が完了し、各アイテムの結果が正しく返る。

---

## 実装計画

### 修正方針（推奨）

対象3タスクのタスク層のセッション取得を `get_reusable_sync_transaction()` から `_db_manager.get_sync_session()` に変更し、サービス側の per-item コミット設計に合わせる。サービス層は変更不要。

```python
# 変更前（3箇所共通）
from repom.database import get_reusable_sync_transaction

with get_reusable_sync_transaction() as session:
    ...

# 変更後
from repom.database import _db_manager

with _db_manager.get_sync_session() as session:
    ...
```

変更対象の関数：
- `_execute_sync_youtube_thumbnails()`
- `_execute_purge_assets()`
- `_execute_restore_assets()`

### 代替案

各サービスの `session.commit()` を除去して一括コミットに統一する。ただし1件のエラーで全件ロールバックになるため非推奨。

---

## 完了基準

- [ ] 複数アイテムを対象とした `assets.sync-youtube-thumbnails` が最後まで完走する
- [ ] 複数アイテムを対象とした `assets.purge-assets` が最後まで完走する
- [ ] `asset_ids` 複数指定の `assets.restore-assets` が最後まで完走する
- [ ] `sync_pending_youtube_thumbnails` / `sync_failed_youtube_thumbnails` cron で複数件が正常処理される
- [ ] テストが通る

---

## 関連ファイル

- `src/fast_domain/assets/tasks/assets.py`（`_execute_sync_youtube_thumbnails`, `_execute_purge_assets`, `_execute_restore_assets`）
- `src/fast_domain/assets/services/youtube_thumbnail_sync_service.py`（`_sync_thumbnail_model`）
- `src/fast_domain/assets/services/asset_purge_service.py`（`purge_asset`）
- `src/fast_domain/assets/services/asset_restore_service.py`（`restore_asset`）
- `submod/repom/repom/database.py`（`get_reusable_sync_transaction`, `get_sync_transaction`, `get_sync_session`）

---

## 関連資料

- mine-py Proposal: `001_fast_domain_youtube_thumbnail_sync_session_conflict.md`

## ステータス

- **作成日**: 2026-04-18
- **優先度**: 高
- **複雑度**: 低

---

## 問題説明

`poetry run invoke assets.sync-youtube-thumbnails` を複数アイテムが対象となる条件で実行すると、2件目以降の処理で以下のエラーが発生しタスクが失敗する。

```
sqlalchemy.exc.InvalidRequestError: Can't operate on closed transaction inside context manager.
Please complete the context manager before emitting further commands.
```

---

## 根本原因

タスク層とサービス層のセッション管理設計が矛盾している。

### タスク層（`assets/tasks/assets.py`）

```python
with get_reusable_sync_transaction() as session:
    service = YoutubeThumbnailSyncService(session=session)
    results = service.sync_thumbnails(...)
```

`get_reusable_sync_transaction()` は内部で `_db_manager.get_sync_transaction()` を呼ぶ。これは実装上 `with session.begin(): yield session` であり、**ブロック全体で1つのトランザクションを維持する**設計。

### サービス層（`assets/services/youtube_thumbnail_sync_service.py`）

`_sync_thumbnail_model()` はアイテムの処理ごとに `session.commit()` を呼ぶ。

```python
def _sync_thumbnail_model(self, youtube, *, force=False):
    ...
    youtube.thumbnail_sync_status = ThumbnailSyncStatus.FAILED
    self.session.commit()   # ← トランザクションが閉じてしまう
    ...
    self.session.commit()   # 成功時も同様
```

`session.begin()` コンテキスト内で `session.commit()` を呼ぶと、その時点でトランザクションが終了する。その後のループ次アイテムで遅延ロード（lazy load）が発生した瞬間、閉じたトランザクション上での操作として `InvalidRequestError` になる。

---

## 影響範囲

- `sync_thumbnails()` が複数アイテムを処理する場合（`asset_ids` 複数指定、または `mode` 指定での候補クエリ）で、ループの2件目以降が必ず失敗する
- cron ジョブ `sync_pending_youtube_thumbnails` / `sync_failed_youtube_thumbnails` も同様に影響を受ける

---

## 期待される動作

複数アイテムがある場合も全件処理が完了し、各アイテムの結果（synced / failed / skipped）が正しく返る。

---

## 実装計画

### 修正方針（推奨）

タスク層のセッション取得を `get_reusable_sync_transaction()` から `get_sync_session()` 相当に変更し、サービス側の per-item コミット設計に合わせる。

サービス層の `_sync_thumbnail_model()` は per-item コミットを前提とした設計（エラー時のロールバック粒度がアイテム単位）のため、変更不要。

```python
# assets/tasks/assets.py の _execute_sync_youtube_thumbnails
# 変更前
from repom.database import get_reusable_sync_transaction

with get_reusable_sync_transaction() as session:
    ...

# 変更後
from repom.database import _db_manager

with _db_manager.get_sync_session() as session:
    ...
```

### 代替案

`_sync_thumbnail_model()` 内の `session.commit()` をすべて除去し、タスク層の一括コミットに統一する。ただしエラー時のロールバック粒度が全件単位になるため、1件の失敗で全件がロールバックされる副作用がある。per-item コミットの維持が望ましいため非推奨。

---

## 完了基準

- [ ] 複数アイテムを対象とした `assets.sync-youtube-thumbnails` が最後まで完走する
- [ ] `sync_pending_youtube_thumbnails` cron で複数件が正常処理される
- [ ] テストが通る

---

## 関連ファイル

- `src/fast_domain/assets/tasks/assets.py`（`_execute_sync_youtube_thumbnails`）
- `src/fast_domain/assets/services/youtube_thumbnail_sync_service.py`（`_sync_thumbnail_model`）
- `submod/repom/repom/database.py`（`get_reusable_sync_transaction`, `get_sync_transaction`, `get_sync_session`）

---

## 関連資料

- mine-py Proposal: `001_fast_domain_youtube_thumbnail_sync_session_conflict.md`
