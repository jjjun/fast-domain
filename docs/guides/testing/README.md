# Fast Domain Testing Guide

> 📘 **このディレクトリについて**: fast-domain のテスト戦略とベストプラクティスを解説します

---

## 📚 ドキュメント構成

### 1. [基本的なテスト](basic_testing.md) 📗

**対象**: すべての開発者（初心者〜中級者）

**内容**:
- テストの階層構造（Unit Tests / Integration Tests）
- 最初のテストを書く
- Fixtures の使い方（db_test, test_config, auth_client_factory）
- Factory の使い方（factory-boy）
- Mock vs 実DB の使い分け
- Repository Pattern A/B のサポート
- ベストプラクティス
- サンプルコード
- よくある質問

**読むべきタイミング**: fast-domain でテストを書き始めるとき

---

### 2. [非同期テスト](async_testing.md) 📕

**対象**: 非同期処理を使う開発者（中級者〜上級者）

**内容**:
- Async/Sync セッション管理
- 選択マトリックスと決定フローチャート
- Sync Repository パターン
- Async Repository パターン
- 動作しない組み合わせ
- トラブルシューティング
- 高度な Fixtures パターン
- 高度な Factory パターン
- パフォーマンス最適化

**読むべきタイミング**: async/await を使う Repository やエンドポイントをテストするとき

---

### 3. [Repository Pattern A/B Guide](../repository_pattern_guide.md) 📙

**対象**: Repository を使うすべての開発者

**内容**:
- Pattern A（推奨）と Pattern B（非推奨）の違い
- fast-domain の自動対応機能
- 使用例とベストプラクティス
- 移行ガイド
- テストでの使い方

**読むべきタイミング**: Repository を定義するとき、Pattern A/B について知りたいとき

---

## 🎯 学習フロー

```
1. 基本的なテストから始める
   ↓
   [basic_testing.md] を読む
   - 最初のテスト（Unit/Integration）
   - Fixtures と Factory の基本
   - Mock vs 実DB
   ↓
2. 非同期処理が必要になったら
   ↓
   [async_testing.md] を読む
   - Async/Sync セッション管理
   - Repository パターンの選択
   - トラブルシューティング
```

---

## 📊 テスト実行コマンド

```bash
# 全テスト実行
poetry run pytest -v

# カバレッジ付き
poetry run pytest --cov

# 単体テストのみ
poetry run pytest tests/unit_tests/ -v

# 統合テストのみ
poetry run pytest tests/integration_tests/ -v

# 特定のファイル
poetry run pytest tests/unit_tests/endpoints/test_endpoint_decorators.py -v

# 高速実行（カバレッジなし）
poetry run pytest --no-cov
```

---

## 🔍 クイックリファレンス

### いつ Mock を使う？

| テスト目的 | 推奨 | 参照 |
|----------|------|------|
| デコレータのロジック | Mock | [基本的なテスト](basic_testing.md#1-いつ-mock-を使うか) |
| エラーハンドリング | Mock | [基本的なテスト](basic_testing.md#1-いつ-mock-を使うか) |
| CRUD操作の動作 | 実DB | [基本的なテスト](basic_testing.md#2-いつ実db-を使うか) |
| 非同期処理 | 実DB | [非同期テスト](async_testing.md) |

### どのセッションを使う？

| Repository タイプ | ユーザー作成 | セッション | 参照 |
|------------------|------------|----------|------|
| Sync Repository | `create_db_test_users_sync()` | `db_test` | [非同期テスト](async_testing.md#sync-repository-パターン推奨) |
| Async Repository | `create_db_test_users()` | `async_db_test` | [非同期テスト](async_testing.md#async-repository-パターン) |
| API テストのみ | `create_test_user_with_role()` | - | [基本的なテスト](basic_testing.md#認証テスト用-fixtures) |

---

## 📖 関連ドキュメント

- [repom Testing Guide](../../../submod/repom/docs/guides/testing/README.md) - Transaction Rollback パターンの詳細
- [Decorators Guide](../decorators/README.md) - デコレータの使い方
- [factory-boy Documentation](https://factoryboy.readthedocs.io/) - factory-boy の公式ドキュメント
- [pytest Documentation](https://docs.pytest.org/) - pytest の公式ドキュメント

---

**最終更新:** 2026-03-08  
**バージョン:** 2.0.0
