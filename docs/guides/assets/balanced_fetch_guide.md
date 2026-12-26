# Balanced Fetch ガイド

## 概要

`fetch_balanced` は、定期タスクで「新規データ」と「stale データ」をバランスよく処理するための汎用ユーティリティです。

新規データが多い時間帯は新規に多くの枠を割り当て、少ない時間帯は stale で補填します。
枠配分をコード側で管理するため、データ量の変動に関係なく `limit` 内で安定した処理量を維持できます。

assets の maintenance service では、直接 `fetch_balanced()` を呼ばず、原則として `BalancedBatchMixin` を使います。ただし `check_sites_balanced()` と `sync_thumbnails_balanced()` は、並列度設定が 1 より大きいとき `fetch_balanced()` を直接呼びます（後述の「fast-domain 内での利用」を参照）。

---

## 基本 API

低レベル utility:

```python
from fast_domain.utils.fetch import fetch_balanced
```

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

assets service 向け Mixin:

```python
from fast_domain.assets.services._balanced_batch_mixin import BalancedBatchMixin
```

```python
class MyService(BalancedBatchMixin[MyModel, MyResult]):
    def _list_candidates(self, mode: str, limit: int) -> list[MyModel]:
        ...

    def _process_one(
        self,
        item: MyModel,
        *,
        force: bool = False,
        **process_kwargs,
    ) -> MyResult:
        ...
```

`process_balanced(limit=..., force=..., **process_kwargs)` は `mode="new"` と `mode="stale"` の候補取得を `fetch_balanced()` に渡し、取得した候補を `_process_one()` で順に処理します。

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
| 新規が `limit` を満たした | stale は呼ばれない。`new_fn` は `new_quota` 件までしか返さないため、実際に起こるのは `limit = 1` のときだけ |
| stale が存在しない | 新規のみで返す（不足分は補填しない） |
| `limit = 1` | `new_quota = 1`、新規 1 件を試みる |

---

## fast-domain 内での利用

現行の assets maintenance service は、次の 4 系統で `BalancedBatchMixin` を使います。

- `AssetVerificationService.verify_assets_balanced()`
- `LinkSiteCheckService.check_sites_balanced()`
- `LinkScreenshotSyncService.sync_screenshots_balanced()`
- `YoutubeThumbnailSyncService.sync_thumbnails_balanced()`

### Service 実装パターン

```python
class LinkSiteCheckService(BalancedBatchMixin[AssetItemLinkModel, SiteCheckResult]):
    def _list_candidates(self, mode: str, limit: int) -> list[AssetItemLinkModel]:
        return self._query_check_candidates(mode=mode, limit=limit)

    def _process_one(
        self,
        item: AssetItemLinkModel,
        *,
        force: bool = False,
        source: str = "manual",
    ) -> SiteCheckResult:
        return self._check_link_model(item, force=force, source=source)

    def check_sites_balanced(
        self,
        *,
        limit: int,
        force: bool = False,
        source: str = "manual",
    ) -> list[SiteCheckResult]:
        return self.process_balanced(limit=limit, force=force, source=source)
```

このサンプルは並列度が 1 以下のときの経路です。実際の `check_sites_balanced()` と `sync_thumbnails_balanced()` は、並列度設定（`site_check_parallelism` / `thumbnail_sync_parallelism`）が 1 より大きい場合、`process_balanced()` を経由せず `fetch_balanced()` を直接呼んで候補をまとめて取得し、並列処理用の経路（`_check_link_models()` / `_sync_thumbnail_models()`）に渡します。`sync_screenshots_balanced()` は `fetch_balanced()` で候補をまとめて選び、`_sync_screenshot_models()` に渡してバッチ処理します。`screenshot_parallelism` が 1 のときは共有ブラウザで順次キャプチャし、1 より大きいときはキャプチャを並列化します。`verify_assets_balanced()` は `process_balanced()` を使います。

`AssetVerificationService` は候補が model ではなく asset ID のため、`BalancedBatchMixin[int, AssetVerificationResult]` として実装します。`YoutubeThumbnailSyncService` も同様に ID ベース（`BalancedBatchMixin[int, ThumbnailSyncResult]`）で、`_process_one()` が ID から model を読み込み直します。`source` のような追加 context は `process_balanced(..., source=source)` から `_process_one()` へ渡します。

```python
class AssetVerificationService(BalancedBatchMixin[int, AssetVerificationResult]):
    def verify_assets_balanced(
        self,
        *,
        limit: int,
        source: str = "scheduled",
    ) -> list[AssetVerificationResult]:
        return self.process_balanced(limit=limit, source=source)

    def _list_candidates(self, mode: str, limit: int) -> list[int]:
        return self.list_candidate_ids(mode=mode, limit=limit)

    def _process_one(
        self,
        item: int,
        *,
        force: bool = False,
        source: str = "scheduled",
    ) -> AssetVerificationResult:
        return self.verify_asset(item, source=source)
```

---

## Task からの呼び出し

`assets.verify` / `assets.link.check-sites` / `assets.link.sync-screenshots` / `assets.youtube.sync-thumbnails` の既定 `mode` は `balanced` です。`assets.youtube.download` は例外で、既定 `mode="new"` であり、受け付ける `mode` は `new` / `failed` / `all` のみです（`balanced` と `stale` は指定できません）。

`assets.youtube.sync-thumbnails` を例に、task が受け取る引数と処理の順序を示します。task 本体の引数は次のとおりです。

```python
def sync_thumbnails(
    c, asset_ids: str = None, limit: int = 100, mode: str = "balanced", force: bool = False
):
    ...
```

この task は `@task(track=True, api_enabled=True, arq_cron=...)` で登録されています。`arq_cron` の内容は次のとおりです。

- cron は毎日 20 時 30 分に、既定の引数でこの task を実行します。
- cron 実行のタイムアウトは、`config.assets.external_fetch_deadline_seconds` に 100 を掛けた秒数です。100 は `limit` の既定値と同じ値です。`external_fetch_deadline_seconds` が既定値の 60 秒であれば、タイムアウトは 6000 秒になります。

ほかの task の実行時刻と、時刻を評価するタイムゾーンは、[Assets Configuration の Task Discovery Note](./configuration.md#task-discovery-note) を参照してください。

task 本体は次の順序で処理します。

1. `asset_ids` が指定されていれば、ID のリストに変換します。
2. ID が指定されている場合は、`mode` を検証せずに、指定された ID だけを処理して結果を返します。このときは `source="api"` を渡します。
3. ID が指定されていない場合は、`mode` を検証します。`balanced`、`new`、`stale`、`all`、`failed` 以外の値は `ValueError` になります。
4. `mode` が `balanced` のときは `YoutubeThumbnailSyncService.sync_thumbnails_balanced()` を呼びます。`new`、`stale`、`all`、`failed` のときは balanced を使わず、`YoutubeThumbnailSyncService.sync_thumbnails(mode=...)` で通常の selector 経路を使います。どちらの場合も `source="cron"` を渡します。

`source` は、asset ごとの job log に記録する実行元です。値の意味は [Assets Guide の Writer](./README.md#writer) を参照してください。

failed retry 用の定期実行には、`*-failed` task を使います。

---

## asset_ids バイパスパターン

`asset_ids` を明示指定した場合は balanced を適用せず、指定 ID をそのまま処理します。
これにより、手動再処理や API 経由の個別実行が balanced の挙動に影響を受けません。

```python
if parsed_ids:
    return _execute_verify_assets(parsed_ids, mode="all", source="manual")
```

`asset_ids` 指定時の `mode="all"` は、候補選択を行わず明示 ID をそのまま処理することを示す返却 payload 用の値です。

---

## downstream プロジェクトでの利用パターン

downstream プロジェクトが service class を持つ場合は、`BalancedBatchMixin` を優先します。

```python
class MyItemSyncService(BalancedBatchMixin[MyItem, SyncResult]):
    def sync_items_balanced(self, *, limit: int) -> list[SyncResult]:
        return self.process_balanced(limit=limit)

    def _list_candidates(self, mode: str, limit: int) -> list[MyItem]:
        if mode == "new":
            return self._query_new(limit=limit)
        if mode == "stale":
            return self._query_stale(limit=limit)
        raise ValueError(f"unsupported balanced mode: {mode}")

    def _process_one(self, item: MyItem, *, force: bool = False) -> SyncResult:
        return self._sync_item(item)
```

関数単位の小さな処理では、`fetch_balanced()` を直接使っても構いません。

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

- `src/fast_domain/utils/fetch.py` — 低レベル utility
- `src/fast_domain/assets/services/_balanced_batch_mixin.py` — assets service 向け共通実装
- `src/fast_domain/assets/services/asset_verification_service.py` — `verify_assets_balanced`
- `src/fast_domain/assets/services/link_site_check_service.py` — `check_sites_balanced`
- `src/fast_domain/assets/services/link_screenshot_sync_service.py` — `sync_screenshots_balanced`
- `src/fast_domain/assets/services/youtube_thumbnail_sync_service.py` — `sync_thumbnails_balanced`
- `src/fast_domain/assets/tasks/assets/verification.py` — verify タスク
- `src/fast_domain/assets/tasks/assets/link.py` — link check / screenshot タスク
- `src/fast_domain/assets/tasks/assets/youtube.py` — youtube thumbnail タスク
- `docs/guides/assets/configuration.md` — タスク一覧
