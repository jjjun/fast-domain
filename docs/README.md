# Documentation - fast-domain

Fast Domain プロジェクトのドキュメント構造です。

## 📂 ディレクトリ構造

```
docs/
├── README.md           # このファイル
├── guides/             📘 使い方ガイド
├── ideas/              💡 機能提案・アイデア
├── research/           🔬 技術調査
├── technical/          🔧 実装判断記録
└── issue/              📋 問題管理
    ├── README.md
    ├── active/         # 作業中・未着手
    └── completed/      # 完了済み（001, 002, ...）
```

## 📖 各ディレクトリの役割

### guides/ - 使い方ガイド
機能の使い方を説明する実用的なマニュアル。

**命名**: `<feature_name>_guide.md`

### ideas/ - 機能提案
アイデア段階の提案（250-350行制限）。

**命名**: `<feature_name>.md`

### research/ - 技術調査
技術的な実現可能性を調査する詳細資料。

**命名**: `<topic_name>.md`

### technical/ - 実装判断記録
実装済み機能の「なぜこうなったか」を記録。

**命名**: `<feature_name>_technical.md`

### issue/ - 問題管理
実装タスクの管理と記録。完了時に`completed/`へ移動して連番付与。

**命名**: 
- `active/`: `XXX_<name>.md`
- `completed/`: `NNN_<name>.md` (NNN: 001, 002, ...)

## 🔄 情報のライフサイクル

```
ideas/ → research/ → issue/active/ → issue/completed/ → technical/ → guides/
```

詳細は各ディレクトリのREADME.mdを参照してください。
