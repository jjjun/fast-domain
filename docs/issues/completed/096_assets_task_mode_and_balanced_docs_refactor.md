# Issue: assets task mode 引数と balanced 実装資料の整理

## ステータス

- **作成日**: 2026-04-29
- **優先度**: 中
- **複雑度**: 中
- **起点**: `src/fast_domain/assets` / `docs/guides/assets` 調査
- **完了日**: 2026-04-29

## 問題説明

`src/fast_domain/assets` と `docs/guides/assets` を確認したところ、#067 / #084 / #085 / #086 / #093 で主要な assets リファクタリングは進んでいる一方、task 層と balanced fetch 資料に小さな不整合と重複が残っている。

### CODE-1: public task の `mode` 引数が一部 no-op になっている

- **ファイル**:
  - `src/fast_domain/assets/tasks/assets/link.py`
  - `src/fast_domain/assets/tasks/assets/youtube.py`
  - `src/fast_domain/assets/tasks/assets/verification.py`
- **概要**:
  `check_sites()`, `sync_screenshots()`, `sync_thumbnails()` は public task signature に `mode="new"` を持つが、`asset_ids` 未指定時は常に balanced 実行へ進み、指定された `mode` は使われない。`asset_ids` 指定時も `_execute_*` へ `mode` を渡していないため、実質的に no-op になっている。

  さらに、以下の parser は現行コードから呼ばれていない。

  - `_parse_site_check_mode()`
  - `_parse_screenshot_sync_mode()`
  - `_parse_thumbnail_sync_mode()`
  - `_parse_verification_mode()`

  failed retry は `check_sites_failed()`, `sync_screenshots_failed()`, `sync_thumbnails_failed()`, `verify_failed()` として分離済みのため、public balanced task に残った `mode` 引数は互換 API なのか、削除漏れなのかが読み取りにくい。

### DUP-1: task result dict の集計・整形が重複している

- **ファイル**:
  - `src/fast_domain/assets/tasks/assets/link.py`
  - `src/fast_domain/assets/tasks/assets/youtube.py`
  - `src/fast_domain/assets/tasks/assets/verification.py`
- **概要**:
  task helper ごとに `sum(...)` による status 集計と `results` list の dict 化が繰り返されている。既存 #086 で balanced service 側の共通化は進んだが、task response の整形はまだ各 task に分散している。

  影響は大きくないが、今後 status を増やす場合に task 間の返却キーや count 条件がずれやすい。

### DUP-2: `AssetVerificationService` だけ balanced service 共通 Mixin の外に残っている

- **ファイル**:
  - `src/fast_domain/assets/services/asset_verification_service.py`
  - `src/fast_domain/assets/services/_balanced_batch_mixin.py`
- **概要**:
  link site check / link screenshot sync / YouTube thumbnail sync は `BalancedBatchMixin.process_balanced()` に寄せられている一方、`AssetVerificationService.verify_assets_balanced()` はまだ `fetch_balanced()` を直接呼んでいる。

  #086 では verification service を将来の適用対象として明示的にスコープ外にしていたため即時バグではない。ただし、`_balanced_batch_mixin.py` の設計は ID list 処理も許容しており、共通化対象として再検討できる。

### DOC-1: balanced fetch guide が現行の `BalancedBatchMixin` 実装を反映していない

- **ファイル**:
  - `docs/guides/assets/balanced_fetch_guide.md`
- **概要**:
  guide は各 service が `fetch_balanced()` を直接呼ぶ例を中心に説明しているが、現行実装では link / screenshot / YouTube thumbnail の balanced 処理は `BalancedBatchMixin` 経由になっている。

  そのため、実装を読む入口として次の情報が不足している。

  - `src/fast_domain/assets/services/_balanced_batch_mixin.py` が共通実装であること
  - service 側は `_list_candidates()` と `_process_one()` を実装する構成になっていること
  - `AssetVerificationService` だけ直接 `fetch_balanced()` を使っている現状の扱い

## 期待される動作

- public task signature は実際に使う引数だけを公開する。互換維持が必要な引数は、no-op ではなく意図をコメントまたは guide に残す。
- unused parser 関数は削除するか、必要な task 経路から利用する。
- task result の status 集計・dict 化は、過度な抽象化にならない範囲で helper 化される。
- `balanced_fetch_guide.md` は、現行実装の `BalancedBatchMixin` と直接 `fetch_balanced()` 利用箇所の違いを説明する。
- `AssetVerificationService` を Mixin 対象に含めるか、対象外にする理由が実装または資料から読み取れる。

## 実装計画

1. `check_sites()`, `sync_screenshots()`, `sync_thumbnails()`, `verify()` の公開引数と Invoke/API からの利用実態を確認する。
2. no-op な `mode` 引数を削除するか、後方互換として残す場合は deprecation コメントとテストで意図を固定する。
3. 未使用の `_parse_*_mode()` を削除する。残す場合は実際の task 経路から呼び出す。
4. task result の集計・整形について、小さな helper で共通化できる箇所を整理する。
5. `AssetVerificationService.verify_assets_balanced()` を `BalancedBatchMixin` に寄せられるか検証し、難しければ対象外理由を guide に明記する。
6. `docs/guides/assets/balanced_fetch_guide.md` を現行の Mixin 構成に更新する。
7. 関連 unit test を更新し、必要に応じて assets task の signature / result 形状を確認するテストを追加する。

## 完了基準

- [x] assets task 配下に未使用の `_parse_*_mode()` が残っていない、または全て実際に呼ばれている。
- [x] public task に no-op の `mode` 引数が残っていない、または後方互換として残す理由が明記されている。
- [x] task result の集計・整形の重複が、読みやすさを損なわない範囲で削減されている。
- [x] `balanced_fetch_guide.md` が `BalancedBatchMixin` を含む現行実装と一致している。
- [x] `AssetVerificationService` の balanced 実装方針がコードまたは guide で明確になっている。
- [x] `poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov` が通る。

## 実装結果

- public maintenance task の既定 `mode` を実挙動に合わせて `balanced` とし、`new` / `stale` / `all` / `failed` を明示した場合は通常 selector 経路を使うようにした。
- `asset_ids` 指定時は balanced selector を bypass し、返却 payload の `mode` は明示 ID 処理を表す `all` に統一した。
- 未使用だった task 個別の `_parse_*_mode()` を削除し、共通の `_parse_maintenance_mode()` に統合した。
- task response の status 集計と result dict 化を `assets.tasks.assets.common` の helper に寄せた。
- `AssetVerificationService` を `BalancedBatchMixin[int, AssetVerificationResult]` に統合し、`source` は `process_balanced(..., source=...)` から処理 context として渡すようにした。
- `docs/guides/assets/balanced_fetch_guide.md` と `docs/guides/assets/configuration.md` を現行の Mixin / task mode 構成に更新した。

検証:

- `poetry run pytest tests/unit_tests/assets/test_asset_tasks.py tests/unit_tests/assets/test_link_tasks.py tests/unit_tests/assets/test_youtube_tasks.py tests/unit_tests/assets/test_balanced_batch_mixin.py tests/unit_tests/assets/test_asset_verification_service.py --no-cov` -> 53 passed
- `poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov` -> 235 passed, 1 skipped
- `poetry run python -m compileall src/fast_domain/assets/tasks/assets src/fast_domain/assets/services` -> passed

## 関連ドキュメント

- [Assets Guide](../../guides/assets/README.md)
- [Balanced Fetch Guide](../../guides/assets/balanced_fetch_guide.md)
- [Assets Testing Guide](../../guides/testing/assets_testing.md)
- [Issue #067: assets 機能のリファクタリング](../completed/067_assets_refactoring_backward_compat_duplicate_performance.md)
- [Issue #086: balanced batch common interface](../completed/086_balanced_batch_common_interface.md)
- [Issue #093: asset failed retry policy](../completed/093_asset_failed_retry_policy.md)
