# Issue: assets sync service の追加並列化設計

## ステータス

- **作成日**: 2026-04-29
- **状態**: completed
- **完了日**: 2026-04-30
- **優先度**: 中
- **対象**: `src/fast_domain/assets/`
- **切り出し元**: [#102: assets 機能の refactoring - perf / security / structure / tests](../completed/102_assets_refactoring_perf_security_structure_tests.md)

## 概要

#102 では assets sync 系 service の主要な security / structure / tests / bounded external I/O 改善を完了した。
この issue では、残った追加並列化の設計だけを独立して扱う。

既に `site_check_parallelism` と `thumbnail_sync_parallelism` は導入済みで、既定値 `1` の opt-in 並列化として動作する。
DB 更新、retry counter 更新、file persistence、commit/rollback は従来通り task session 上で逐次処理する contract を維持している。

## 検討対象

### 1. Playwright screenshot context の並列化

- `LinkScreenshotSyncService.sync_screenshots()` は browser を batch 内で再利用済み。
- 各 link は context を使い捨てる構成になっている。
- context 並列化は CPU / memory / browser resource 消費が大きいため、既定では無効にする。
- 実装する場合は `screenshot_parallelism` のような opt-in 設定を追加し、低い上限から開始する。
- route fulfillment は guarded httpx fetch を使うため、外部 I/O 並列数と browser context 並列数の両方を考慮する必要がある。

### 2. YouTube download の worker concurrency / task limit

- `YoutubeDownloadService` の service 内並列化は重い処理を同一 process 内に集めやすい。
- まずは arq worker 側の concurrency、queue、task limit、deployment guidance で制御できる範囲を確認する。
- guide に推奨設定を固定できるなら、service 内並列化より先に documentation / tests を整備する。
- service 内で並列化する場合は、download process 数、disk I/O、temporary file cleanup、failure persistence の相互作用を明示する。

### 3. DB 更新まで含めた item 単位並列化

- 現在の bounded external I/O は DB mutation を逐次に残している。
- DB 更新まで並列化する場合は、item ごとに独立 session を作る worker 関数へ分離する必要がある。
- retry counter、disabled state、commit/rollback、best-effort failure persistence の contract を再定義する。
- 既存 helper `sync_item_persistence` をそのまま共有できるか、session ownership を含む別 helper が必要か確認する。

## 実装方針

- 既定値は必ず従来互換にする。
- 並列化は opt-in 設定に限定する。
- 外部 I/O と DB mutation を同時に並列化しない段階的実装を優先する。
- resource 上限、timeout、failure persistence のテストを先に設計する。
- large assets change として扱う場合は `docs/guides/testing/assets_testing.md#large-assets-change-verification` の runtime E2E を実行する。

## 完了条件

- 追加並列化する対象を決め、設定名と既定値を guide に明記する。
- 既存の逐次 contract が既定値で維持される unit / integration test を追加する。
- opt-in 並列化の ordering、failure continuation、retry counter 更新をテストで固定する。
- 必要に応じて runtime E2E を実行し、未実行の場合は理由と残リスクを記録する。

## 対応結果

- 追加並列化対象は Playwright link screenshot capture に限定した。
- `AssetConfig.screenshot_parallelism` を追加し、既定値は `1` とした。
- `screenshot_parallelism>1` の場合だけ async Playwright で 1 browser / 複数 context の capture を並列化する。
- DB 更新、retry counter 更新、file persistence、commit/rollback は従来どおり task session 上で候補順に逐次処理する。
- `YoutubeDownloadService` は service 内並列化しない方針とし、ARQ worker concurrency / queue separation / task `limit` で制御する運用を guide に追記した。
- DB mutation まで含む item 単位並列化は session ownership と failure persistence contract を変えるため、今回の対象外とした。

## 検証

```bash
poetry run pytest tests/unit_tests/assets/test_link_screenshot_sync_service.py tests/unit_tests/assets/test_bounded_parallel.py -q --no-cov
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov
```

Runtime E2E は未実行。今回の変更対象は link screenshot capture の opt-in 並列化で、現行の runtime E2E（video / youtube）は変更経路を直接通らないため、pytest の service contract 検証を完了条件とした。実ブラウザでの `screenshot_parallelism>1` の負荷・描画確認は、Playwright が入った隔離 worker 環境で別途確認する余地が残る。

## 関連ドキュメント

- [Assets Guide](../../guides/assets/README.md)
- [Assets Testing Guide](../../guides/testing/assets_testing.md)
- [#102: assets 機能の refactoring - perf / security / structure / tests](../completed/102_assets_refactoring_perf_security_structure_tests.md)
