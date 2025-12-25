# fast-domain Guides

このディレクトリには、fast-domain の各種ガイドが含まれています。

---

## 📚 ガイド一覧

### 🚀 Getting Started

- **[FastAPI Integration Guide](./fastapi_integration.md)** - FastAPI との統合方法
- **[Architecture Vision](./architecture_vision.md)** - アーキテクチャの設計思想

### 🔧 Core Features

- **[Repository Pattern Guide](./repository_pattern_guide.md)** - BaseRepository Pattern A/B サポート
- **[Session Management Update](./session_management_update.md)** ⭐ - repom v2.0+ のセッション管理変更（重要）
- **[Async Support Guide](./async_support_guide.md)** - 非同期サポート
- **[Lifecycle Hooks Guide](./lifecycle_hooks_guide.md)** - ライフサイクルフック
- **[Logging Guide](./logging_guide.md)** - ロギング設定

### 🎨 Decorators

- **[Decorators Guide](./decorators/README.md)** - CRUD デコレータの使い方
  - [list_endpoint](./decorators/list_endpoint.md) - リスト取得
  - [read_endpoint](./decorators/read_endpoint.md) - 単一取得
  - [create_endpoint](./decorators/create_endpoint.md) - 作成
  - [update_endpoint](./decorators/update_endpoint.md) - 更新
  - [delete_endpoint](./decorators/delete_endpoint.md) - 削除

### 🔐 Authentication

- **[Auth Guide](./auth/README.md)** - 認証システムの使い方
  - [Client Guide](./auth/client_guide.md) - クライアント側の実装
  - [Default User Creation](./auth/default_user_creation.md) - デフォルトユーザー作成
  - [Implementation Check](./auth/implementation_check.md) - 実装チェック

### 🧪 Testing

- **[Testing Guide](./testing/README.md)** - テストの書き方
  - [Basic Testing](./testing/basic_testing.md) - 基本的なテスト
  - [Async Testing](./testing/async_testing.md) - 非同期テスト

### 🔄 Migration

- **[Migration: repom.database](./migration_repom_database.md)** - repom v2.0 への移行ガイド

---

## ⚠️ 重要な更新

### repom v2.0 のセッション管理変更

repom v2.0 以降、セッション管理の方法が変更されました。**必ず以下のドキュメントを確認してください**：

👉 **[Session Management Update Guide](./session_management_update.md)**

**主な変更点**:
- ❌ `with get_db_session() as session:` は使用不可
- ✅ FastAPI Depends: `Depends(get_db_session)` は変更なし（そのまま使える）
- ✅ with 文: `with _db_manager.get_sync_session() as session:` を使用

---

## 🎯 クイックリンク

### 最もよく使うガイド

1. **[Session Management Update](./session_management_update.md)** - repom v2.0 の変更
2. **[Repository Pattern Guide](./repository_pattern_guide.md)** - Pattern A/B の使い方
3. **[Decorators Guide](./decorators/README.md)** - CRUD デコレータ
4. **[Testing Guide](./testing/README.md)** - テストの書き方

### repom との統合

- [repom Repository Guide](../../submod/repom/docs/guides/repository/README.md)
- [repom Session Patterns](../../submod/repom/docs/guides/repository/repository_session_patterns.md)
- [repom Testing Guide](../../submod/repom/docs/guides/testing/README.md)

---

## 📝 ドキュメント構造

```
docs/guides/
├── README.md                           # このファイル
├── architecture_vision.md              # アーキテクチャ設計思想
├── async_support_guide.md              # 非同期サポート
├── fastapi_integration.md              # FastAPI 統合
├── lifecycle_hooks_guide.md            # ライフサイクルフック
├── logging_guide.md                    # ロギング
├── migration_repom_database.md         # repom v2.0 移行ガイド
├── repository_pattern_guide.md         # Repository Pattern A/B
├── session_management_update.md        # ⭐ セッション管理更新（重要）
├── auth/                               # 認証関連
│   ├── README.md
│   ├── client_guide.md
│   ├── default_user_creation.md
│   └── implementation_check.md
├── decorators/                         # デコレータ関連
│   ├── README.md
│   ├── list_endpoint.md
│   ├── read_endpoint.md
│   ├── create_endpoint.md
│   ├── update_endpoint.md
│   └── delete_endpoint.md
└── testing/                            # テスト関連
    ├── README.md
    ├── basic_testing.md
    └── async_testing.md
```

---

## 🆕 最近の更新

- **2025-12-25**: Session Management Update Guide 追加（repom v2.0 対応）
- **2025-12-25**: Repository Pattern Guide 更新（Pattern A/B 対応）
- **2025-12-25**: FastAPI Integration Guide 更新（import パス修正）
- **2025-12-25**: Migration Guide 更新（セッション管理パターン）

---

**最終更新**: 2025-12-25
