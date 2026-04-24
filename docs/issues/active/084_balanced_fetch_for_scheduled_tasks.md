# Issue: balanced fetch for scheduled tasks

## ステータス

- **作成日**: 2026-04-24
- **優先度**: 中
- **複雑度**: 中

## 問題説明

現状、定期タスクの「新規処理」と「stale 再処理」は別タスクとして定義されている。

| 通常タスク | stale 専用タスク |
|-----------|----------------|
| `assets.verify` | `assets.verify-stale` |
| `assets.link.check-sites` | `assets.link.check-stale-sites` |

この分離には以下の問題がある。

### 1. stale タスクの有無が不統一

| タスク | stale 専用タスク | failed 専用タスク |
|--------|----------------|----------------|
| verify | あり | あり |
| link check | あり | なし |
| link screenshot | **なし** | あり |
| youtube thumbnail | **なし** | あり |

screenshot / thumbnail では stale 処理は通常タスクの `mode="stale"` として手動実行するしかなく、cron での自動実行が設計上存在しない。

### 2. 「新規データ」と「stale データ」を別ウィンドウで処理している

- 03:00 に通常タスクが新規データを処理
- 03:30 に stale タスクが古いデータを再処理

新規データが少ない時間帯でも stale は fixed limit で枠を使い切り、逆に新規が多い時間帯でも stale に枠が取られる。バランスが取れていない。

### 3. `check-stale-sites` のみ limit なし

```python
# check_stale_sites — limit が指定されておらず全件処理
def check_stale_sites(c):
    return _execute_check_link_sites(mode="stale")
```

他の stale / failed タスクはすべて固定 limit を持つが、`check-stale-sites` だけ全件処理になっており不統一。

### 4. 「未処理」を表す mode 名が揃っていない

| サービス | 「未処理」の mode 名 |
|---------|------------------|
| `AssetVerificationService` | `"pending"` |
| `LinkSiteCheckService` | `"unknown"` |
| `LinkScreenshotSyncService` | `"none"` |
| `YoutubeThumbnailSyncService` | `"none"` |

同じ概念なのに名前が3つある。

### 5. stale 判定ロジックがサービス間でコピーされている

```python
# 全サービスで同じパターンが重複
cutoff = datetime.now(timezone.utc) - timedelta(hours=config.xxx_stale_after_hours)
query = query.filter(Model.synced_at < cutoff)
```

balanced モードを追加する場合、このロジックが4箇所に増える。

---

## 期待される動作

### balanced モードの導入

定期タスクは「新規と stale をバランスよく処理する」balanced モードをデフォルトとして動作する。

- limit の半分を新規（pending / unknown / none）から取得する
- 残り枠を stale から補填する
- 新規が limit の半分に満たない場合、余った枠を stale で埋める
- stale が存在しない場合、新規データで全枠を使う
- `asset_ids` を明示指定した場合は balanced を適用せず、指定 ID をそのまま処理する

### stale 専用タスクの廃止

- `assets.verify-stale` を廃止し、`assets.verify` の balanced モードに統合する
- `assets.link.check-stale-sites` を廃止し、`assets.link.check-sites` の balanced モードに統合する

### 実装方針: `fetch_balanced` ユーティリティ

balanced ロジックを汎用関数として切り出す。各サービスが `new_fn` / `stale_fn` としてクロージャを渡す設計。

```python
T = TypeVar("T")

def fetch_balanced(
    new_fn: Callable[[int], list[T]],
    stale_fn: Callable[[int], list[T]],
    limit: int,
) -> list[T]:
    half = limit // 2
    new_items = new_fn(half)
    remaining = limit - len(new_items)
    stale_items = stale_fn(remaining) if remaining > 0 else []
    return new_items + stale_items
```

この関数はサービスの詳細を持たないため、fast-domain 外での再利用も可能。

各サービス固有のパラメータ（`force`, `source` など）はクロージャ側で扱う。

```python
# 利用例: LinkSiteCheckService
results = fetch_balanced(
    new_fn=lambda n: self._query_check_candidates(mode="unknown", limit=n),
    stale_fn=lambda n: self._query_check_candidates(mode="stale", limit=n),
    limit=limit,
)
return [self._check_link_model(lm, force=force) for lm in results]
```

### balanced モードでの limit 必須化

balanced モードは `limit=None` を許容しない。スケジュール実行では limit を必ず指定する。

---

## 実装計画

### Phase 1: `fetch_balanced` ユーティリティの追加

1. `fast_domain/utils/fetch.py` に `fetch_balanced` を実装する（limit 必須、型安全）
2. `fetch_balanced` のユニットテストを書く（DB 不要）

### Phase 2: mode 名の統一（`"new"` への変更）

3. 各サービスの `"pending"` / `"unknown"` / `"none"` を `"new"` に変更する
   - `AssetVerificationService.list_candidate_ids`
   - `LinkSiteCheckService._query_check_candidates`
   - `LinkScreenshotSyncService._query_sync_candidates`
   - `YoutubeThumbnailSyncService._query_sync_candidates`
4. タスク関数側のデフォルト引数も `"new"` に合わせて更新する
5. mode 名変更に伴うテストを更新する

### Phase 3: verify の統合

6. `AssetVerificationService` に `verify_assets_balanced(limit, source)` を追加する
7. `assets.verify` タスクに balanced をデフォルトとして組み込む（`asset_ids` 指定時はバイパス）
8. `assets.verify` に 03:30 の cron を付与する
9. `assets.verify-stale` タスクを削除する
10. verify 関連のテストを更新する

### Phase 4: link check の統合

11. `LinkSiteCheckService` に `check_sites_balanced(limit, force)` を追加する
12. `assets.link.check-sites` タスクを balanced デフォルトに変更する
13. `assets.link.check-stale-sites` タスクを削除する
14. link check 関連のテストを更新する

### Phase 5: docs / discovery の更新

15. arq / invoke discovery の期待値を更新する
16. `docs/guides/assets/configuration.md` のタスク一覧を更新する

### Phase 6: downstream 向けドキュメントの整備

fast-domain を利用する downstream パッケージ（consumer project）でも `fetch_balanced` パターンを使えるよう、利用ガイドを整備する。

17. `docs/guides/assets/` に balanced fetch の概念・利用方法を記述したガイドを追加する
    - `fetch_balanced` の役割と設計意図
    - `new_fn` / `stale_fn` に渡すクロージャの書き方
    - `asset_ids` バイパスパターンとの組み合わせ方
    - limit 必須の理由と推奨値の考え方
    - import パス: `from fast_domain.utils.fetch import fetch_balanced`
18. downstream プロジェクトが独自サービスに balanced を組み込む際のサンプルを記載する

---

## 確定事項（すり合わせ済み 2026-04-24）

### A. `fetch_balanced` の配置場所 → `fast_domain/utils/` に置く

fast-domain 内に閉じる。downstream は fast-domain に依存しているため同じ import パスで利用できる。repom への移動は今回のスコープ外。

### B. mode 名の統一 → `"new"` に統一する

`"pending"` / `"unknown"` / `"none"` を `"new"` に統一する。

| サービス | 変更前 | 変更後 |
|---------|--------|--------|
| `AssetVerificationService` | `"pending"` | `"new"` |
| `LinkSiteCheckService` | `"unknown"` | `"new"` |
| `LinkScreenshotSyncService` | `"none"` | `"new"` |
| `YoutubeThumbnailSyncService` | `"none"` | `"new"` |

### C. screenshot / youtube thumbnail への適用範囲 → 今回はスコープ外

`assets.link.sync-screenshots` と `assets.youtube.sync-thumbnails` への balanced 適用は今回行わない。Phase 2/3 完了後に別 issue として扱う。

### D. `assets.verify-failed` のスケジュール維持 → 現状維持

`verify-failed` は 6時間ごとの高頻度スケジュールを維持し、balanced とは独立して動かし続ける。balanced の `new_fn` は `"new"` (旧 pending) のみを対象とし、`failed` は含めない。

### E. failed パターンの共通化（今回のスコープ外）

`verify-failed`, `sync-failed-screenshots`, `sync-failed-thumbnails` など、failed 再試行タスクも全サービスで同じ構造を持つ。

```python
# 全タスクで同じパターン
return _execute_xxx(mode="failed", limit=N)
```

ただし、各実装はすでに 1〜2 行程度と単純であり、共通化による恩恵が小さい。今回は `fetch_balanced` の実装・検証を優先し、**failed パターンの共通化はスコープ外とする**。将来的に拡張する場合は別 issue で扱う。

---

## 完了基準

- [x] `fetch_balanced` のユニットテストが通る
- [x] `assets.verify-stale` が discovery / cron に残らない
- [x] `assets.verify` が balanced モードで動作し、cron に登録される
- [x] `assets.link.check-stale-sites` が discovery / cron に残らない
- [x] `assets.link.check-sites` が balanced モードで動作する
- [x] `asset_ids` 指定時は balanced が適用されない
- [x] balanced モードで `limit=None` を渡した場合にエラーになる
- [x] 関連ユニットテストが通る
- [x] `docs/guides/assets/configuration.md` のタスク一覧が更新される
- [ ] downstream 向けの balanced fetch 利用ガイドが `docs/guides/assets/` に追加される

---

## 関連ドキュメント

- `docs/guides/assets/configuration.md`
- `docs/guides/assets/README.md`
- `src/fast_domain/assets/services/asset_verification_service.py`
- `src/fast_domain/assets/services/link_site_check_service.py`
- `src/fast_domain/assets/tasks/assets/verification.py`
- `src/fast_domain/assets/tasks/assets/link.py`
