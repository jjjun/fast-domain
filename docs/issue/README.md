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

---

## 🚧 作業中 Issue

### [#005: discover_routers() でルーティングファイルが読み込まれない問題](active/005_router_discovery_failures.md)
- **作成日**: 2025-11-18
- **優先度**: 高
- **複雑度**: 中
- **概要**: 本番環境でルーティングファイルの読み込み失敗、原因調査と修正
- **状態**: Issue #004 完了待ち
- **ブロッカー**: Issue #004（エラーハンドリング改善）
