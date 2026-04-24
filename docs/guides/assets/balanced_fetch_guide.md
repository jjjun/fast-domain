# Balanced Fetch ガイド

## 概要

`fetch_balanced` は、定期タスクで「新規データ」と「stale データ」をバランスよく処理するための汎用ユーティリティです。

新規データが多い時間帯は新規に多くの枠を割り当て、少ない時間帯は stale で補填します。
枠配分をコード側で管理するため、データ量の変動に関係なく `limit` 内で安定した処理量を維持できます。

---

## インポート

```python
from fast_domain.utils.fetch import fetch_balanced
```

---

## シグネチャ

```python
def fetch_balanced(
    new_fn: Callable[[int], list[T]],
    stale_fn: Callable[[int], list[T]],
    limit: int,
) -> list[T]:
```

| 引数 | 説明 |
|------|------|
| `new_fn` | 整数（quota）を受け取り、新規候補のリストを返す callable |
| `stale_fn` | 整数（quota）を受け取り、stale 候補のリストを返す callable |
| `limit` | 取得する合計件数。正の整数必須 |

---

## 動作ルール

1. `limit // 2` を新規枠（`new_quota`）として確保する
2. `new_fn(new_quota)` を呼び出す
3. `remaining = limit - len(new_items)` を算出する
4. `remaining > 0` のとき `stale_fn(remaining)` を呼び出す
5. `new_items + stale_items` を返す

| 状況 | 結果 |
|------|------|
| 新規が `new_quota` 丁度 | `limit // 2` 件の新規 + 残り枠の stale |
| 新規が `new_quota` 未満 | 余った枠をすべて stale で補填 |
| 新規が `limit` を満たした | stale は呼ばれない |
| stale が存在しない | 新規のみで返す（不足分は補填しない） |
| `limit = 1` | `new_quota = 1`、新規 1 件を試みる |

---

## fast-domain 内での利用例

### AssetVerificationService（verify）

```python
def verify_assets_balanced(self, *, limit: int, source: str = "scheduled"):
    from fast_domain.utils.fetch import fetch_balanced

    ids = fetch_balanced(
        new_fn=lambda n: self.list_candidate_ids(mode="new", limit=n),
        stale_fn=lambda n: self.list_candidate_ids(mode="stale", limit=n),
        limit=limit,
    )
    return [self.verify_asset(asset_id, source=source) for asset_id in ids]
```

### LinkSiteCheckService（check-sites）

```python
def check_sites_balanced(self, *, limit: int, force: bool = False):
    from fast_domain.utils.fetch import fetch_balanced

    link_models = fetch_balanced(
        new_fn=lambda n: self._query_check_candidates(mode="new", limit=n),
        stale_fn=lambda n: self._query_check_candidates(mode="stale", limit=n),
        limit=limit,
    )
    return [self._check_link_model(lm, force=force) for lm in link_models]
```

### LinkScreenshotSyncService（sync-screenshots）

```python
def sync_screenshots_balanced(self, *, limit: int, force: bool = False):
    from fast_domain.utils.fetch import fetch_balanced

    link_models = fetch_balanced(
        new_fn=lambda n: self._query_sync_candidates(mode="new", limit=n),
        stale_fn=lambda n: self._query_sync_candidates(mode="stale", limit=n),
        limit=limit,
    )
    return [self._sync_screenshot_model(lm, force=force) for lm in link_models]
```

### YoutubeThumbnailSyncService（sync-thumbnails）

```python
def sync_thumbnails_balanced(self, *, limit: int, force: bool = False):
    from fast_domain.utils.fetch import fetch_balanced

    youtube_models = fetch_balanced(
        new_fn=lambda n: self._query_sync_candidates(mode="new", limit=n),
        stale_fn=lambda n: self._query_sync_candidates(mode="stale", limit=n),
        limit=limit,
    )
    return [self._sync_thumbnail_model(yt, force=force) for yt in youtube_models]
```

---

## downstream プロジェクトでの利用パターン

downstream プロジェクトが独自サービスに balanced を組み込む際も、同じクロージャパターンを使います。

### 基本パターン

```python
from fast_domain.utils.fetch import fetch_balanced

class MyItemSyncService:
    def sync_items_balanced(self, *, limit: int) -> list[SyncResult]:
        items = fetch_balanced(
            new_fn=lambda n: self._query_new(limit=n),
            stale_fn=lambda n: self._query_stale(limit=n),
            limit=limit,
        )
        return [self._sync_item(item) for item in items]

    def _query_new(self, limit: int) -> list[MyItem]:
        return (
            self.session.query(MyItem)
            .filter(MyItem.synced_at.is_(None))
            .limit(limit)
            .all()
        )

    def _query_stale(self, limit: int) -> list[MyItem]:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        return (
            self.session.query(MyItem)
            .filter(MyItem.synced_at < cutoff)
            .limit(limit)
            .all()
        )
```

### タスク関数からの呼び出し

```python
def _execute_sync_items_balanced(*, limit: int) -> dict:
    with get_reusable_sync_transaction() as session:
        service = MyItemSyncService(session=session)
        results = service.sync_items_balanced(limit=limit)

    return {
        "mode": "balanced",
        "synced_count": sum(1 for r in results if r.status == "synced"),
        "failed_count": sum(1 for r in results if r.status == "failed"),
    }

@task(track=True, api_enabled=True, arq_cron={"hour": 4, "minute": 0})
def sync_items(c, asset_ids: str = None, limit: int = 50):
    parsed_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None
    if parsed_ids:
        return _execute_sync_items(parsed_ids)  # asset_ids 指定時は balanced をバイパス
    return _execute_sync_items_balanced(limit=limit)
```

---

## asset_ids バイパスパターン

`asset_ids` を明示指定した場合は balanced を適用せず、指定 ID をそのまま処理します。
これにより、手動再処理や API 経由の個別実行が balanced の挙動に影響を受けません。

```python
if parsed_ids:
    return _execute_verify_assets(parsed_ids, source="manual")
# 指定なし → balanced
return _execute_verify_assets_balanced(limit=limit, source="manual")
```

---

## limit の設計指針

| 考慮点 | 推奨 |
|--------|------|
| `limit=None` は不可 | 必ず正の整数を渡す。`None` は `ValueError` |
| スケジュール実行 | サービスのデータ量・処理時間を基準に 50〜100 を目安にする |
| 手動実行のデフォルト | 同じ limit をそのまま使う（`verify` は 100、`check-sites` は 50） |
| `limit=1` | 新規 1 件を優先して取得する（stale は取得されない可能性がある） |

---

## 関連ファイル

- `src/fast_domain/utils/fetch.py` — 実装
- `src/fast_domain/assets/services/asset_verification_service.py` — `verify_assets_balanced`
- `src/fast_domain/assets/services/link_site_check_service.py` — `check_sites_balanced`
- `src/fast_domain/assets/services/link_screenshot_sync_service.py` — `sync_screenshots_balanced`
- `src/fast_domain/assets/services/youtube_thumbnail_sync_service.py` — `sync_thumbnails_balanced`
- `src/fast_domain/assets/tasks/assets/verification.py` — verify タスク
- `src/fast_domain/assets/tasks/assets/link.py` — link check / screenshot タスク
- `src/fast_domain/assets/tasks/assets/youtube.py` — youtube thumbnail タスク
- `docs/guides/assets/configuration.md` — タスク一覧
