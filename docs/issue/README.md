# Issue Management

Fast Domain プロジェクトの問題管理。

## 📋 Issue ステータス

### active/ - 作業中・未着手
現在進行中または計画中のタスク。

### completed/ - 完了済み
完了したタスクを連番で管理（001, 002, ...）。

## 🔄 ワークフロー

```
1. 問題発見 → active/XXX_name.md 作成
2. 実装作業
3. 完了 → completed/NNN_name.md へ移動（連番付与）
4. このREADME.mdを更新
```

## 📝 Issue テンプレート

```markdown
# Issue: [Title]

## ステータス
- **作成日**: YYYY-MM-DD
- **優先度**: 高/中/低
- **複雑度**: 高/中/低

## 問題説明
[何が問題か]

## 期待される動作
[どうあるべきか]

## 実装計画
1. ステップ1
2. ステップ2

## 完了基準
[何が達成されれば完了か]

## 関連ドキュメント
[リンク]
```

---

## 📊 完了済み Issue

### [#001: テスト環境の改善](completed/001_test_environment_improvements.md)
- **完了日**: 2025-11-17
- **概要**: SQLAlchemy警告解消、config fixture実装、pytest-cov導入
- **成果**: Phase 1-2完了、テスト27/27成功、カバレッジ51%

### [#002: CRUDテストとファクトリの導入](completed/002_crud_tests_and_factories.md)
- **完了日**: 2025-11-18
- **概要**: db_test fixtureを使用した実際のDB操作テスト、factory-boy導入
- **成果**: 17の統合テスト追加、全67テスト成功、カバレッジ65%

### [#004: ルーター読み込みのエラーハンドリング改善](completed/004_router_discovery_error_handling.md)
- **完了日**: 2025-11-18
- **概要**: discover_routers() のエラーログ整備、logging モジュール導入
- **成果**: logging_config.py作成、詳細なエラーログ実装、全72テスト成功

### [#003: repom設定をfast-domainに統合](completed/003_integrate_repom_config_with_fast_domain.md)
- **完了日**: 2025-11-17
- **概要**: CONFIG_HOOKでrepomとfast-domainの設定を統合、`data/repom/`と`data/fast_domain/`に分離
- **成果**: config.pyリファクタリング、全27テスト成功、データ構造統一

### [#010: セッションライフサイクルが崩れる（暗黙セッション利用時の update/delete）](completed/010_session_lifecycle_broken_implicit_session.md)
- **完了日**: 2025-12-27
- **概要**: 暗黙セッション使用時に `update_endpoint` / `delete_endpoint` が閉じたセッションで保存・削除してしまう問題を修正
- **成果**: ラッパー全体を `_db_manager` 管理のセッションで実行するよう変更し、同期/非同期の回帰統合テストを追加

### [#011: load_models() の実行タイミング問題](completed/011_load_models_timing_issue.md)
- **完了日**: 2026-01-28
- **概要**: config.py のモジュールimport時に load_models() が自動実行される問題を修正
- **成果**: 
  - FastAPI lifespan で自動ロード（`fastapi_startup`）
  - Invoke タスクファイルインポート前にロード（`invoke_tasks`）
  - CLI ツール起動時に明示的ロード（`cli_create_admin`）
  - 全305テスト成功、カバレッジ80%維持

### [#012: テスト内でDBを自動準備する運用の確立](completed/012_test_db_setup_in_tests.md)
- **完了日**: 2026-02-05
- **概要**: _db_manager 用テーブル作成をテスト内で自動化
- **成果**: 手動のDB作成なしで統合テストが成功

### [#013: タスクローダーの複数ディレクトリ対応](completed/013_task_loader_multiple_directories.md)
- **完了日**: 2026-02-05
- **概要**: パッケージベース運用に方針変更しクローズ
- **成果**: repom discovery に統一、ディレクトリ複数対応は保留

### [#007: update_endpoint に array_fields パラメータを追加](completed/007_update_endpoint_array_fields.md)
- **完了日**: 2026-02-05
- **概要**: update_endpoint に array_fields を追加して標準化
- **成果**: 配列フィールド更新がデコレータで完結

### [#014: Arq Redis Docker 自動化と起動連携](completed/014_arq_redis_docker_automation.md)
- **完了日**: 2026-02-13
- **概要**: Redis の Docker 起動/停止/疎通確認と API 起動前の自動起動を統合
- **成果**: Redis 管理 CLI/Info コマンド/起動フック/Unit+Integration テスト追加

### [#015: Redis ポート設定のハードコード問題](completed/015_redis_port_hardcoded_values.md)
- **完了日**: 2026-02-24
- **概要**: Redis ポート設定が複数ファイルにハードコードされている問題を解決（SSOT 原則の実現）
- **成果**: 
  - テスト: 具体的な値から動的参照に変更
  - ドキュメント: 標準値 + 注記に統一
  - ポート変更テスト: 6380 に変更してもテスト成功確認
  - 全テスト: 319 passed, 17 skipped で成功

### [#016: invoke info タスクが PostgreSQL 未起動時に停止する](completed/016_invoke_info_hang_with_postgres_down.md)
- **完了日**: 2026-03-06
- **概要**: `db_type=postgres` かつ PostgreSQL 停止時に `invoke repom.info` / `invoke dev.fast-domain-info` が TaskLog 作成フェーズで停止する問題を解決
- **成果**: 
  - Issue #017 の実装により自動的に解決
  - track=False タスクは DB 接続をスキップ
  - info 系タスクがハングせず即座に完了

### [#017: invoke タスク単位で TaskLog 保存 on/off を制御できるようにする](completed/017_task_level_invoke_tracking_control.md)
- **完了日**: 2026-03-06
- **概要**: `config.tasks.enable_tracking` の全体制御に加えて、タスクごとに DB 保存対象を切り替える仕組みを実装
- **成果**: 
  - カスタム @task デコレータ実装完了
  - track パラメータでタスク単位制御
  - デフォルト（track=False）で DB 接続不要
  - 全44テスト成功、全333テスト成功

### [#018: PostgreSQL Database Name Mismatch](completed/018_postgres_database_name_mismatch.md)
- **完了日**: 2026-03-06
- **概要**: `poetry run invoke repom.info` で PostgreSQL 接続テストが失敗
- **原因**: fast-domain が `config.postgres.database` をhardcodeして repom の設計を無視
- **修正**: `config_hook.py` で `config.db_name = "fast_domain"` を設定し、`postgres.database` の hardcode を削除
- **成果**: repom の設計パターンに統一、`postgres_db` が `config.db_name` から環境別DB名を正しく生成

### [#006: Lifecycle Hooks の実装](active/006_lifespan_configuration.md)
- **作成日**: 2025-11-21
- **優先度**: 中
- **複雑度**: 中
- **概要**: 親プロジェクトから lifecycle hooks を設定可能にする
- **状態**: 実装完了（mine-py での検証待ち）
- **主な機能**:
  - `FastDomainConfig.lifecycle_hooks` で複数の lifecycle 関数を設定
  - 起動時: 配列の順序で実行、終了時: 逆順（LIFO）
  - エラー時は起動中断
- **成果**: Phase 1-3完了、全89テスト成功、カバレッジ76%


### [#008: ユーザ管理と認証機能の実装](active/008_fastapi_users_authentication.md)
- **作成日**: 2025-12-14
- **優先度**: 高
- **複雑度**: 高
- **概要**: FastAPI Users を使用したユーザ管理とロールベースアクセス制御（RBAC）
- **状態**: Phase 1 完了（単体テスト済み）、Phase 2 実装中
- **主な機能**:
  - FastAPI Users 統合（JWT認証）
  - ロール: admin, user, guest
  - `@require_role` デコレータでエンドポイント制限
  - `config.enable_auth` でオン/オフ切替
- **実装Phase**: Phase 1（基本認証✅） → Phase 2（RBAC） → Phase 3（既存デコレータ統合）

### [#009: 認証統合テストの async/sync 非互換性問題](active/009_auth_integration_tests_async_sync_incompatibility.md)
- **作成日**: 2025-12-14
- **優先度**: 低（単体テストでカバー済み）
- **複雑度**: 高（インフラストラクチャの変更が必要）
- **概要**: FastAPI Users（async）と repom（sync）の統合テスト非互換性
- **状態**: 保留（Phase 2, 3 完了後に取り組む）
- **問題**: `db_test` fixture（sync Session）と FastAPI Users（async Session 必須）の不一致
- **対応**: 単体テスト（9/9成功）で認証ロジックをカバー、実運用で動作検証

### [#020: Invoke タスクの API 公開・実行可否をタスク定義で制御する](active/020_invoke_api_task_exposure_control.md)
- **作成日**: 2026-03-08
- **優先度**: 高
- **複雑度**: 高
- **概要**: `@task(api_enabled=True)` のタスクのみ API 一覧表示・API 実行を許可する仕組みを追加
- **状態**: 調査完了・設計待ち
- **主な検討点**:
  - タスクメタデータ拡張（decorator）
  - API 一覧エンドポイント追加
  - API 実行エンドポイント追加（権限・監査・エラーハンドリング）

### [#024: 依存関係の脆弱性通知確認と対応方針整理](active/024_dependency_vulnerability_review.md)
- **作成日**: 2026-03-18
- **優先度**: 中
- **複雑度**: 中
- **概要**: GitHub Dependabot が検出した依存関係の脆弱性を整理し、対応優先順位と方針を決める
- **状態**: 未着手

### [#021: API 実行時に TaskLog が保存されない（監査・重複チェック不可）](completed/021_invoke_api_tasklog_tracking_for_track_true.md)
- **完了日**: 2026-03-10
- **優先度**: 高
- **複雑度**: 中
- **概要**: API 経由実行で TaskLog が保存されず、監査とセキュリティの観点で問題。API は `track` 属性に関係なく常に記録する設計に変更
- **成果**:
  - API 経由は無条件で TaskLog 作成（track属性無視）
  - `track` 属性は CLI 実行時のみに影響
  - 重複実行チェックを API でも適用
  - unit test 追加（test_execute_api_task_tracks_even_when_track_false）
  - ドキュメント更新（api.md, README.md, tracked_task.md）
  - 全テスト 367 passed, 17 skipped で成功

### [#022: TaskLogManager クラスで CLI と API の TaskLog ロジックを統一](completed/022_tasklog_manager_refactor_to_unify_cli_and_api.md)
- **完了日**: 2026-03-10
- **優先度**: 中
- **複雑度**: 中
- **概要**: executor.py と service.py に重複実装されていた TaskLog ライフサイクル（作成・更新・終了）を `TaskLogManager` クラスで統一
- **成果**:
  - `src/fast_domain/invoke/manager.py` を新規作成し、create/update/finalize ロジックを集約
  - executor.py / service.py の重複処理を削除して共通マネージャー経由に統一
  - 重複実行防止（DB + psutil 確認）と is_running の終了処理を共通化
  - ユニットテスト追加・既存テスト更新後、全体テスト 385 passed, 17 skipped を確認

### [#013: Asset Verification の運用設計](completed/013_asset_verification_runtime_design.md)
- **完了日**: 2026-03-17
- **優先度**: 中
- **複雑度**: 中
- **概要**: ffprobe 配備方針、Arq worker 常駐方針、環境別前提、failure 時方針を運用設計として確定
- **成果**:
  - production 方針を Docker-first（worker に ffprobe 同梱）で確定
  - ffprobe 不在時を warning（verification_failed）扱いとする方針を確定
  - downstream 利用可否は consumer project 判断とする責務分離を明確化
  - 実装 TODO を Issue #012 Phase 3 に移管

### [#019: CONFIG_HOOK の `config.exec_env` 判定で `db_type` が期待通りに切り替わらない](completed/019_exec_env_conditional_db_type_not_applied.md)
- **完了日**: 2026-03-07
- **概要**: `config.db_type = 'sqlite' if config.exec_env == 'test' else 'postgres'` がテスト時に期待通り動作しない問題を解決
- **原因**: `field(default=os.getenv(...))` により import 時点で `exec_env` が固定化され、pytest 側の `EXEC_ENV='test'` 設定が遅すぎた
- **対応**: repom 方式を適用（`tests/conftest.py` で `EXEC_ENV='test'` を import より前に設定）
- **成果**: 
  - 全333テスト成功、カバレッジ69%
  - 回帰時のハング/大量失敗（59件）すべて解消
  - `/memories/repo/config_hook_test_env.md` にドキュメント化



