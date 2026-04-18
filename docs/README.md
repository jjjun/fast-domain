# Documentation - fast-domain

Fast Domain プロジェクトのドキュメント構造です。

## 📂 ディレクトリ構造

```
docs/
├── README.md           # このファイル
├── guides/             📘 使い方ガイド
│   ├── auth/           🔐 認証・ユーザー管理
│   │   ├── README.md   # 認証ガイド（サーバー側）
│   │   ├── client_guide.md
│   │   ├── default_user_creation.md
│   │   └── implementation_check.md
│   ├── decorators/     🎨 CRUDデコレータ
│   ├── testing/        🧪 テストガイド
│   ├── repository_pattern_guide.md  # 🆕 Pattern A/B サポート
│   ├── architecture_vision.md
│   ├── lifecycle_hooks_guide.md
│   └── logging_guide.md
├── ideas/              💡 機能提案・アイデア
├── proposals/          🤝 他 package / project への提案
├── technical/          🔧 実装判断記録
└── issue/              📋 問題管理
    ├── README.md
    ├── active/         # 作業中・未着手
    └── completed/      # 完了済み（001, 002, ...）
```

## 📖 各ディレクトリの役割

### guides/ - 使い方ガイド
機能の使い方を説明する実用的なマニュアル。

**主要ガイド:**

- **[repository_pattern_guide.md](guides/repository_pattern_guide.md)**: BaseRepository Pattern A/B サポート 🆕
  - Pattern A（推奨）と Pattern B（非推奨）の違い
  - fast-domain の自動対応機能と内部実装
  - 使用例、ベストプラクティス、移行ガイド

- **[decorators/](guides/decorators/)**: CRUDデコレータガイド 🎨
  - list_endpoint, read_endpoint, create_endpoint など
  - Pattern A/B 自動対応
  
- **[testing/](guides/testing/)**: テスト戦略とベストプラクティス 🧪
  - Unit Tests / Integration Tests
  - Repository Pattern A/B のテスト方法

**命名**: `<feature_name>_guide.md`

#### guides/auth/ - 認証・ユーザー管理 🔐
認証機能とユーザー管理に関するドキュメント。

- **README.md**: サーバー側認証ガイド（FastAPI Users統合）
- **client_guide.md**: クライアント側実装ガイド（Next.js + TypeScript）
- **default_user_creation.md**: デフォルトユーザー自動作成
- **implementation_check.md**: 実装とドキュメントの整合性チェック

### ideas/ - 機能提案
アイデア段階の提案（250-350行制限）。

**命名**: `<feature_name>.md`

### proposals/ - 他 package / project への提案
`fast-domain` から downstream project や関連 package に向けて出す提案文書。
未確定だが共有したい仕様調整、修正依頼、責務分離の整理を扱う。

**命名**: `NNN_<target>_<slug>.md`

### technical/ - 実装判断記録
実装済み機能の「なぜこうなったか」を記録。

**命名**: `<feature_name>_technical.md`

### issue/ - 問題管理
実装タスクの管理と記録。完了時に`completed/`へ移動して連番付与。

**命名**: 
- `active/`: `XXX_<name>.md`
- `completed/`: `NNN_<name>.md` (NNN: 001, 002, ...)

## 🔄 情報のライフサイクル

```text
ideas/ → issue/active/ → issue/completed/ → technical/ → guides/
proposals/ → issue/active/ または target project 共有 → guides/ / technical/
```

詳細は各ディレクトリのREADME.mdを参照してください。
