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

---

## 🚧 作業中 Issue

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

### [#007: update_endpoint に array_fields パラメータを追加](active/007_update_endpoint_array_fields.md)
- **作成日**: 2025-12-09
- **優先度**: 中
- **複雑度**: 中
- **概要**: 配列フィールドの更新処理を標準化
- **状態**: 提案段階
- **主な機能**:
  - `@update_endpoint(repository, array_fields=["field1", "field2"])` でゼロコード実装
  - 配列フィールドの特殊処理を自動化
  - 後方互換性を維持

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

### [#013: タスクローダーの複数ディレクトリ対応](active/013_task_loader_multiple_directories.md)
- **作成日**: 2026-01-30
- **優先度**: 中
- **複雑度**: 中
- **概要**: invoke タスクローダーで複数ディレクトリからタスクを読み込めるように改善
- **状態**: 計画中
- **主な機能**:
  - `task_directories` プロパティ追加（複数ディレクトリ指定）
  - `get_task_directories()`, `add_task_directory()` メソッド追加
  - ルーター検出と同じ API パターンで統一
  - タスクのマージ処理と名前衝突検出
- **実装Phase**: Phase 1（Config拡張） → Phase 2（loader修正） → Phase 3（エラーハンドリング） → Phase 4（テスト・ドキュメント）

### [#014: テスト内でDBを自動準備する運用の確立](active/014_test_db_setup_in_tests.md)
- **作成日**: 2026-02-04
- **優先度**: 高
- **複雑度**: 中
- **概要**: テスト実行時にテーブルが自動生成されるよう、fixtures とモデルロード経路を整理
- **状態**: 計画中

