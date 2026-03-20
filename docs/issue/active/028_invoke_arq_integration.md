# Issue #028: Invoke と Arq の統合（現行実装ベース）

## ステータス
- **作成日**: 2025-12-29
- **優先度**: 中
- **複雑度**: 中
- **状態**: Active（Phase 1-3 実装済み / Phase 4 は将来拡張）
- **最終更新**: 2026-03-17

## 背景

当初この issue は「invoke タスクを Arq による定期実行へ統合する」ための包括 issue として作成された。

その後、invoke 側は別 issue で段階的に大きく進んだため、当初計画（Phase 1/2）は現在のコード状態と一致しない箇所がある。

本ドキュメントは、現行実装に合わせて再定義する。

## 現状実装サマリ（2026-03-17 時点）

### すでに実装済み

1. invoke タスク定義・ローダー
- `fast_domain.invoke.task` デコレータで `track` / `api_enabled` を制御可能
- `config.tasks.task_packages` からのタスクロード

2. TaskLog 基盤
- `TaskLog` モデル、Repository、Manager（`TaskLogManager`）を実装済み
- CLI 実行（TrackedExecutor）と API 実行で同一の TaskLog ライフサイクル方針を適用

3. API 実行基盤
- `GET /tasks`（`api_enabled=True` のみ）
- `POST /tasks/{task_name}/run`
- `GET /tasks/logs`, `GET /tasks/logs/{log_id}`
- API 実行は `track` 属性に関係なく、`enable_tracking=True` なら記録する方針を実装済み

4. assets 連携（オンデマンド）
- create 後の `verify_asset_job` enqueue を実装済み
- `src/fast_domain/assets/tasks/arq_worker.py` に最小 WorkerSettings（functions + redis_settings）あり

### 未実装（この issue の残タスク）

1. Arq cron による定期実行の標準化
- `cron_jobs` を含む WorkerSettings の標準運用テンプレート
- `verify_assets(mode=stale/failed)` の定期実行

2. Worker 起動導線の標準化
- worker 起動コマンド（例: `poetry run arq ...` を含む運用手順）
- worker module の読み込み方針

3. 設定拡張
- `config.arq.worker_module`
- `config.arq.cron_enabled`

4. ドキュメント・テスト
- cron 実行の統合テスト
- worker 運用（再起動・監視）ドキュメント

## ゴール（再定義）

この issue のゴールは、次の 2 点に集約する。

1. invoke/asset タスクを Arq worker で「常駐 + cron 実行」できる状態にする
2. 設定・起動手順・テストを揃え、consumer project が再現可能にする

## 決定事項（2026-03-17）

1. Worker の責務分割
- まずは 1 worker で運用し、負荷が観測された段階で worker 分離を検討する

2. Cron 実行ポリシー
- 初期対象は `failed` と `stale`
- 安全運用のため `limit` を指定して段階的に処理する

3. ArqConfig 拡張
- `config.arq.worker_module` を追加する
- `config.arq.cron_enabled` を追加する

4. 起動導線の標準化
- 実行エンジンとしては Arq CLI を正準とする
- 開発者向け導線は invoke タスクに統一し、invoke から Arq CLI を呼び出す

5. `create_invoke_task` の扱い
- 需要はあるが、設計複雑度が高いため本 issue ではスコープ外とする
- 別 issue として切り出し、要件整理と調査を先に行ってから実装する
- 切り出し先: [029_create_invoke_task_for_arq_bridge.md](./029_create_invoke_task_for_arq_bridge.md)

## 実装計画（現行）

### Phase 1（完了済み）: invoke 実行基盤
- [x] カスタム `@task`（`track` / `api_enabled`）
- [x] ローダー経由のタスク発見
- [x] CLI 実行導線

### Phase 2（完了済み）: API と TaskLog
- [x] TaskLog モデル・Repository・Manager
- [x] API 実行（`GET /tasks`, `POST /tasks/{task_name}/run`）
- [x] TaskLog 参照 API（`/tasks/logs`）
- [x] Unit / Integration テスト整備

### Phase 3（進行対象）: Arq cron 統合
- [x] WorkerSettings に `cron_jobs` を組み込む実装を追加
- [x] `verify_assets(mode=stale/failed)` の定期実行ジョブを追加
- [x] worker 起動コマンドと設定読み込みを標準化（invoke 導線 + Arq CLI 実行）
- [x] `config.arq.worker_module` / `config.arq.cron_enabled` を追加
- [x] cron 実行の統合テストを追加
- [x] deployment/運用ドキュメントを更新

### Phase 4（将来拡張）
- [ ] retry / timeout / dead-letter 等の高度運用
- [ ] 手動トリガー API
- [ ] 実行キャンセル

## 013 からの移管内容

Issue #013（運用設計完了）から、次を本 issue で実装する。

- [x] `verify_assets(mode=stale/failed)` を Arq cron で定期実行
- [x] worker の常駐運用（再起動・監視）手順の標準化
- [x] ffprobe 導入済み worker runtime（CLI 常駐運用）を前提としたデプロイ手順の文書化

## 現時点の主要ギャップ

1. `create_invoke_task()` ヘルパーは未実装
- 当初案にはあったが、現行実装では未提供
- 本 issue ではスコープ外。別 issue で要件整理後に実装する
- 切り出し先: [029_create_invoke_task_for_arq_bridge.md](./029_create_invoke_task_for_arq_bridge.md)

## 完了基準（更新）

### Phase 3 完了条件
- [x] `cron_jobs` を含む worker 設定で定期実行が動作する
- [x] `verify_assets(mode=stale/failed)` がスケジュールで実行される
- [x] worker 起動手順が 1 コマンドで再現できる
- [x] `worker_module` / `cron_enabled` が設定可能
- [x] 関連 Unit / Integration テストが成功する
- [x] 運用ドキュメント（ローカル・CI・本番）が整備される

### 全体完了条件
- [x] invoke + arq 連携の仕様がガイドと一致する
- [x] 013 から移管された実装 TODO が完了している

## 関連 Issue

- **Issue #013: Asset Verification の運用設計（完了）**
  - [014_asset_verification_runtime_design.md](../completed/014_asset_verification_runtime_design.md)

- **Issue #017: invoke タスク単位 tracking 制御（完了）**
  - [019_task_level_invoke_tracking_control.md](../completed/019_task_level_invoke_tracking_control.md)

- **Issue #020: invoke API 公開制御（完了）**
  - [022_invoke_api_task_exposure_control.md](../completed/022_invoke_api_task_exposure_control.md)

- **Issue #021: API 実行時 TaskLog 記録（完了）**
  - [023_invoke_api_tasklog_tracking_for_track_true.md](../completed/023_invoke_api_tasklog_tracking_for_track_true.md)

- **Issue #022: TaskLogManager 統合（完了）**
  - [024_tasklog_manager_refactor_to_unify_cli_and_api.md](../completed/024_tasklog_manager_refactor_to_unify_cli_and_api.md)

- **Issue #023: create_invoke_task による Invoke-Arq ブリッジ（進行中）**
  - [029_create_invoke_task_for_arq_bridge.md](./029_create_invoke_task_for_arq_bridge.md)

## 関連ファイル

- `src/fast_domain/arq/tasks.py`
- `src/fast_domain/invoke/decorators.py`
- `src/fast_domain/invoke/loader.py`
- `src/fast_domain/invoke/service.py`
- `src/fast_domain/invoke/manager.py`
- `src/fast_domain/invoke/routes.py`
- `src/fast_domain/arq/config.py`
- `src/fast_domain/assets/tasks/arq_worker.py`
- `src/fast_domain/assets/tasks/assets.py`
- `docs/guides/invoke/README.md`
- `docs/guides/invoke/api.md`

## メモ

- この issue は「invoke 基盤そのもの」よりも「Arq cron 統合」にフォーカスを移した。
- 既存実装を前提に、Phase 3 の不足分を埋めることで 013 の実装フェーズ要件を満たす。
- 2026-03-17 実装進捗: ArqConfig 拡張（worker_module / cron_enabled）、assets arq_worker の cron_jobs 追加、invoke 経由 worker 起動タスク（`arq.worker-start*`）を実装済み。
- 2026-03-20 整理: Arq の invoke タスク本体を `src/fast_domain/arq/tasks.py` へ移し、`fast_domain.tasks.arq` は discovery 互換の再公開モジュールとして維持。


