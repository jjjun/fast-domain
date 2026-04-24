# Issue: balanced バッチ処理の共通インターフェース化

## ステータス

- **作成日**: 2026-04-24
- **完了日**: 2026-04-24
- **優先度**: 低
- **複雑度**: 中（設計と既存サービスのリファクタが必要）

## スコープ決定（2026-04-24）

| 対象 | 方針 | 理由 |
|------|------|------|
| DB の enum 値 | **対象外** | ドメイン意味論が異なる・マイグレーションコストが高い |
| mode 文字列 (`"new"`, `"stale"`) | **対象外（現状維持）** | すでに統一済み |
| **タスク戻り値のキー名** | **✅ 統一する** | コード変更のみ・DB 無関係 |
| Mixin / Protocol の導入 | **✅ 案 A（Mixin クラス）を採用** | 下記「提案」を参照 |

## 背景

issue 084・085 で以下の4サービス全てに `fetch_balanced` パターンが揃った。

| サービス | balanced メソッド |
|---------|------------------|
| `AssetVerificationService` | `verify_assets_balanced(*, limit, source)` |
| `LinkSiteCheckService` | `check_sites_balanced(*, limit, force)` |
| `LinkScreenshotSyncService` | `sync_screenshots_balanced(*, limit, force)` |
| `YoutubeThumbnailSyncService` | `sync_thumbnails_balanced(*, limit, force)` |

各 `*_balanced` メソッドは全て同じ構造を持つ。

```python
def X_balanced(self, *, limit: int, force: bool = False) -> list[Result]:
    items = fetch_balanced(
        new_fn=lambda n: self._query_candidates("new", n),
        stale_fn=lambda n: self._query_candidates("stale", n),
        limit=limit,
    )
    return [self._process_one(item, force=force) for item in items]
```

## 現状の繰り返しコード

### サービス層（4箇所）

各サービスの `*_balanced` メソッドは構造が同一で、違いは型のみ。

| サービス | candidates 型 | process_one |
|---------|--------------|-------------|
| `AssetVerificationService` | `list[int]`（ID） | `verify_asset(id, source=source)` |
| `LinkSiteCheckService` | `list[AssetItemLinkModel]` | `_check_link_model(lm, force=force)` |
| `LinkScreenshotSyncService` | `list[AssetItemLinkModel]` | `_sync_screenshot_model(lm, force=force)` |
| `YoutubeThumbnailSyncService` | `list[AssetItemYoutubeModel]` | `_sync_thumbnail_model(yt, force=force)` |

**非対称点**: `AssetVerificationService` だけ `fetch_balanced` に `list[int]` を渡す。
他の3サービスはモデルオブジェクトを渡す。

### タスク層（4箇所）

`_execute_*_balanced` 関数は全て `{"mode": "balanced", ...カウント..., "results": list[dict]}` を返すが、
カウントキーの名前が統一されていない。

| 関数 | カウントキー |
|-----|------------|
| `_execute_verify_assets_balanced` | `verified_count`, `failed_count` |
| `_execute_check_link_sites_balanced` | `ok_count`, `redirect_count`, `error_count`, `skipped_count` |
| `_execute_sync_link_screenshots_balanced` | `synced_count`, `failed_count`, `skipped_count` |
| `_execute_sync_youtube_thumbnails_balanced` | `synced_count`, `failed_count`, `skipped_count` |

## 提案

### 案 A: Mixin クラス（推奨）

`BalancedBatchMixin` を定義し、各サービスが継承する。

```python
# src/fast_domain/assets/services/_balanced_batch_mixin.py
from typing import Generic, TypeVar
from fast_domain.utils.fetch import fetch_balanced

T = TypeVar("T")
R = TypeVar("R")


class BalancedBatchMixin(Generic[T, R]):
    """fetch_balanced を使ったバッチ処理の共通実装を提供する Mixin。

    継承クラスは以下を実装する:
    - _list_candidates(mode: str, limit: int) -> list[T]
    - _process_one(item: T, *, force: bool = False) -> R
    """

    def _list_candidates(self, mode: str, limit: int) -> list[T]:
        raise NotImplementedError

    def _process_one(self, item: T, *, force: bool = False) -> R:
        raise NotImplementedError

    def process_balanced(self, *, limit: int, force: bool = False) -> list[R]:
        items = fetch_balanced(
            new_fn=lambda n: self._list_candidates("new", n),
            stale_fn=lambda n: self._list_candidates("stale", n),
            limit=limit,
        )
        return [self._process_one(item, force=force) for item in items]
```

各サービスの `*_balanced` メソッドは `process_balanced` の薄いラッパーになる。

### 案 B: Protocol のみ（型チェック目的）

実装の共通化はせず、型システム上の契約として `BalancedBatchService` Protocol を定義する。

```python
from typing import Protocol, TypeVar

T = TypeVar("T")

class BalancedBatchService(Protocol[T]):
    def _list_candidates(self, mode: str, limit: int) -> list[T]: ...
    def process_balanced(self, *, limit: int, force: bool = False) -> list: ...
```

実装の重複は残るが、インターフェースの一貫性を静的型検査で担保できる。

### 案 C: 現状維持（抽象化しない）

各 `_execute_*_balanced` は 15〜20 行程度と小さいため、
サービス数が増えない限り抽象化の恩恵は限定的。

現時点ではこのまま運用し、5サービス目が加わった段階で再検討する。

## 設計上の注意点

### `AssetVerificationService` の非対称性と将来統合パス

**Phase 2 の対象外**（`verify_assets_balanced` は現行のまま保持する）。

将来統合する際の設計は以下の通りで、Mixin は現時点からこの拡張を妨げないよう設計する。

| 差異 | 現3サービス | `AssetVerificationService` | 統合時の対処 |
|------|------------|--------------------------|-------------|
| candidates の型 | `list[Model]` | `list[int]`（ID） | `T = int` として `BalancedBatchMixin[int, R]` に対応済み |
| `_process_one` の引数 | `force: bool` | `source: str`（force 概念なし） | `_process_one` 内で `force` を無視する実装を許容する |

**将来統合時のイメージ（参考）:**

```python
class AssetVerificationService(BalancedBatchMixin[int, AssetVerificationResult]):
    # _list_candidates は list[int] を返す — T=int で Mixin に対応
    def _list_candidates(self, mode: str, limit: int) -> list[int]:
        return self.list_candidate_ids(mode=mode, limit=limit)

    # force は verification に概念がないため無視
    def _process_one(self, item: int, *, force: bool = False) -> AssetVerificationResult:
        return self.verify_asset(item, source="scheduled")
```

**Mixin の設計要件（将来統合を妨げないために）:**

1. `T` に制約を設けない（`int` も Model も受け入れる）
2. `_process_one` の `force` 引数はオプションとし、実装側が無視できることをドキュメントに明記する
3. `process_balanced` は `force=False` をデフォルトで渡すだけとし、Mixin 内部で `force` の意味を解釈しない

### タスク層のカウントキー統一（決定済み）

**方針: 共通キー + サービス固有の詳細キー** で構成する。

**共通キー（全 `_execute_*_balanced` に必須）**

| キー | 意味 |
|------|------|
| `processed_count` | 正常に処理できた件数 |
| `failed_count` | 処理に失敗した件数 |
| `skipped_count` | スキップした件数（手動除外・無効等） |

**サービス固有の詳細キー（任意追加）**

| 関数 | 現在のキー | 統一後 |
|------|-----------|--------|
| `_execute_verify_assets_balanced` | `verified_count` | `processed_count` に改名 |
| `_execute_check_link_sites_balanced` | `ok_count`, `redirect_count`, `error_count`, `skipped_count` | `processed_count`（ok + redirect 合算）+ `ok_count`, `redirect_count` を詳細キーとして残す。`error_count` → `failed_count` |
| `_execute_sync_link_screenshots_balanced` | `synced_count` | `processed_count` に改名 |
| `_execute_sync_youtube_thumbnails_balanced` | `synced_count` | `processed_count` に改名 |

統一後の戻り値イメージ:

```python
# 全サービス共通の基底構造
{
    "mode": "balanced",
    "processed_count": int,
    "failed_count": int,
    "skipped_count": int,
    "results": list[dict],
    # check-sites のみ追加
    # "ok_count": int,
    # "redirect_count": int,
}
```

## 実装方針

### Phase 1: タスク戻り値キーの統一（決定済み）

1. `_execute_verify_assets_balanced` の `verified_count` を `processed_count` に改名する
2. `_execute_check_link_sites_balanced` を以下に変更する
   - `ok_count` + `redirect_count` → `processed_count`（合算）
   - `ok_count` / `redirect_count` は詳細キーとして残す
   - `error_count` → `failed_count` に改名する
3. `_execute_sync_link_screenshots_balanced` の `synced_count` を `processed_count` に改名する
4. `_execute_sync_youtube_thumbnails_balanced` の `synced_count` を `processed_count` に改名する
5. 上記変更に合わせてテストを更新する

### Phase 2: Mixin 導入（案 A 選択済み）

1. `src/fast_domain/assets/services/_balanced_batch_mixin.py` を作成する
   - `T` に制約を設けない（将来 `int` 対応を妨げないため）
   - `_process_one` の `force` はオプション引数とし「実装側が無視可能」とドキュメントに明記する
2. `LinkSiteCheckService`, `LinkScreenshotSyncService`, `YoutubeThumbnailSyncService` に適用する
3. `AssetVerificationService` は **今回対象外**（`verify_assets_balanced` は現行のまま保持）
4. 既存の公開メソッド名（`sync_screenshots_balanced` 等）は残し、内部を `process_balanced()` 委譲にする
5. Mixin の unit test を追加する

## 完了基準

### Phase 1（タスク戻り値キー統一）

- [x] 全 `_execute_*_balanced` の戻り値に `processed_count` / `failed_count` / `skipped_count` が揃う
- [x] `check-sites` は `ok_count` / `redirect_count` を詳細キーとして保持する
- [x] 関連するテストが更新され、全ユニットテストが通る

### Phase 2（Mixin 導入、案 A）

- [x] `BalancedBatchMixin` が定義される（`T` 無制約・`force` 無視可を明記）
- [x] `LinkSiteCheckService`, `LinkScreenshotSyncService`, `YoutubeThumbnailSyncService` で `*_balanced` が Mixin 経由になる
- [x] `AssetVerificationService` は対象外のまま（将来統合パスをコメントで残す）
- [x] 既存のすべてのユニットテストが通る

## 前提判断

- **✅ DB enum 統一: 対象外**
- **✅ タスク戻り値キー統一: Phase 1 として実施**
- **✅ Mixin / Protocol の案: 案 A（BalancedBatchMixin）を採用**
- **✅ `AssetVerificationService` の扱い: 今回は除外。Mixin は将来統合できる設計にする**

## 関連

- issue 084: `fetch_balanced` ユーティリティの追加・verify / link check への適用
- issue 085: screenshot / youtube thumbnail への balanced fetch 適用
- `src/fast_domain/utils/fetch.py`
- `src/fast_domain/assets/services/asset_verification_service.py`
- `src/fast_domain/assets/services/link_site_check_service.py`
- `src/fast_domain/assets/services/link_screenshot_sync_service.py`
- `src/fast_domain/assets/services/youtube_thumbnail_sync_service.py`
