# fast-domain Guides

このディレクトリには、fast-domain の各種ガイドが含まれています。

---

## 📚 ガイド一覧

### 🚀 Getting Started

- **[Architecture Vision](./architecture_vision.md)** - アーキテクチャの設計思想

### 🔧 Core Features

- **[Repository Pattern Guide](./repository_pattern_guide.md)** - BaseRepository Pattern A/B サポート
- **[Async Support Guide](./async_support_guide.md)** - 非同期サポート
- **[Lifecycle Hooks Guide](./lifecycle_hooks_guide.md)** - ライフサイクルフック
- **[Logging Guide](./logging_guide.md)** - ロギング設定

### 🧵 Arq / Redis

- **[Arq Guides](./arq/README.md)** - Arq + Redis 統合
  - [Arq Redis Pool Integration](./arq/arq_integration.md)
  - [Redis Docker Automation](./arq/redis_docker.md)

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

---

## 🎯 クイックリンク

### 最もよく使うガイド

1. **[Repository Pattern Guide](./repository_pattern_guide.md)** - Pattern A/B の使い方
2. **[Decorators Guide](./decorators/README.md)** - CRUD デコレータ
3. **[Testing Guide](./testing/README.md)** - テストの書き方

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
├── lifecycle_hooks_guide.md            # ライフサイクルフック
├── logging_guide.md                    # ロギング
├── repository_pattern_guide.md         # Repository Pattern A/B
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
├── arq/                                # Arq/Redis 関連
│   ├── README.md
│   ├── arq_integration.md
│   └── redis_docker.md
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
