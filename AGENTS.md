# AI Agent Instructions for fast-domain

## プロジェクト概要

fast-domain は **repom** を基盤としたCRUDアプリケーションフレームワークです。デコレータベースのシンプルなAPIで、高速にドメインモデルのCRUD操作を実装できます。

## 🎯 最優先ドキュメント

### テストコードに関する作業を行う場合

**必ず `/docs/guides/testing_guide.md` を最初に読んでください。**

このガイドには以下の重要な情報があります:
- テストの階層構造（Unit Tests vs Integration Tests）
- Fixtures の使い分け（db_test, test_config, mock_repository）
- factory-boy の使い方（build(), build_batch()）
- Mock と実DB の使い分け基準
- Transaction Rollback パターンの理解
- ベストプラクティスとサンプルコード

**testing_guide.md を読まずにテストコードを書かないでください。**

### デコレータに関する作業を行う場合

**必ず `/docs/guides/decorators/README.md` を最初に読んでください。**

このガイドには以下の重要な情報があります:
- デコレータの概要と使い方
- Optional Result Pattern の説明
- Signature Modification Pattern の技術的背景
- 各デコレータへのリンク

**decorators/README.md を読まずにデコレータを使用しないでください。**

## 📚 ドキュメント構造

```
docs/
├── guides/
│   ├── testing_guide.md              ⭐ テスト関連はまずこれを読む
│   ├── architecture_vision.md        # プロジェクトの設計思想
│   └── decorators/
│       ├── README.md                 ⭐ デコレータ関連はまずこれを読む
│       ├── list_endpoint.md          # リスト取得デコレータ
│       ├── read_endpoint.md          # 単一取得デコレータ
│       ├── create_endpoint.md        # 作成デコレータ
│       ├── update_endpoint.md        # 更新デコレータ
│       └── delete_endpoint.md        # 削除デコレータ
└── issue/
    ├── active/                       # 進行中のIssue
    └── completed/                    # 完了したIssue
```

## 🔧 プロジェクト構造

```
fast-domain/
├── src/fast_domain/          # 本体コード
│   ├── decorators.py         # CRUDデコレータ（1400行、コア機能）
│   ├── routes.py             # ルーティング
│   ├── config.py             # 設定管理
│   ├── file_upload_service.py
│   └── schemas/              # Pydantic schemas
├── tests/                    # テストコード
│   ├── unit_tests/           # 単体テスト（Mock使用、50テスト）
│   │   ├── test_decorators.py    # デコレータロジック（23テスト）
│   │   ├── test_config.py
│   │   └── ...
│   ├── integration_tests/    # 統合テスト（実DB使用、17テスト）
│   │   ├── test_crud_with_real_db.py  # CRUD動作（17テスト）
│   │   └── ...
│   ├── fixtures/
│   │   └── test_models/      # テスト用モデル（User, Product）
│   ├── factories.py          # factory-boy（Task, User, Product）
│   └── conftest.py           # pytest fixtures
├── docs/                     # ドキュメント
├── data/fast_domain/         # 実行時データ
└── submod/repom/             # repom submodule
```

## 🧪 テスト戦略

### 現在のテスト状況

- **テスト総数**: 202テスト（単体169 + 統合30）
- **成功率**: 98.5%（199パス、3スキップ）
- **実行時間**: 11.30秒
- **カバレッジ**: 74%
  - decorators.py: 95%
  - testing.py: 82%
  - schemas.py: 100%
  - config.py: 92%
  - auth/schemas.py: 100%

### テストの種類

1. **Unit Tests（単体テスト）** - `tests/unit_tests/`
   - Mock を使用
   - DB依存を排除
   - 高速実行（5秒未満）
   - デコレータのロジックをテスト
   - 169テスト

2. **Integration Tests（統合テスト）** - `tests/integration_tests/`
   - 実DBを使用（SQLite in-memory）
   - Transaction Rollback で分離
   - やや低速（6秒程度）
   - CRUD操作の実際の動作をテスト
   - 30テスト（auth 関連含む）

### 重要な判断基準

**Mock を使うべき場合:**
- デコレータのロジックテスト
- エラーハンドリングのテスト
- 外部依存がある場合

**実DB を使うべき場合:**
- CRUD操作の動作検証
- Transaction の動作確認
- データベース制約のテスト

**詳細は `/docs/guides/testing_guide.md` を参照してください。**

## 🏗️ 依存関係

### repom への依存

fast-domain は repom を基盤としています:
- **BaseModel**: SQLAlchemy モデルのベースクラス
- **Repository**: CRUD操作のインターフェース
- **Transaction Rollback**: テスト分離パターン
- **create_test_fixtures()**: テスト用 fixtures

### その他の依存

- **FastAPI**: Web フレームワーク
- **SQLAlchemy**: ORM
- **pytest**: テストフレームワーク
- **factory-boy**: テストデータ生成（3.3.3）
- **Faker**: ダミーデータ生成（38.0.0）

## 📋 開発フロー

### 新機能追加の流れ

1. **要件確認**
   - Issue を確認（`docs/issue/active/`）
   - 関連ドキュメントを読む

2. **テスト設計**
   - **必ず `/docs/guides/testing_guide.md` を読む**
   - Mock か実DB かを判断
   - Factory が必要か検討

3. **テスト実装**
   - Unit Tests を先に書く（Mock）
   - Integration Tests を後に書く（実DB）
   - factory-boy を活用

4. **本体実装**
   - デコレータを使う場合は `/docs/guides/decorators/` を参照
   - Optional Result Pattern を理解
   - Signature Modification Pattern を理解

5. **検証**
   ```bash
   poetry run pytest -v           # 全テスト実行
   poetry run pytest --cov        # カバレッジ付き
   ```

6. **ドキュメント更新**
   - 必要に応じてガイドを更新
   - Issue を完了に移動

## ⚠️ 重要な注意事項

### テストコードを書く前に

1. **必ず `/docs/guides/testing_guide.md` を読む**
2. Mock と実DB の使い分けを理解する
3. Transaction Rollback パターンを理解する
4. Fixtures の使い分けを理解する

### デコレータを使う前に

1. **必ず `/docs/guides/decorators/README.md` を読む**
2. Optional Result Pattern を理解する
3. Signature Modification Pattern を理解する
4. 各デコレータの個別ドキュメントを確認する

### コードを書くときの原則

- **ドキュメントファースト**: 関連ドキュメントを先に読む
- **テストファースト**: テストを先に書く
- **段階的実装**: 小さく分けて実装する
- **カバレッジ維持**: 65%以上を維持する

## 🔍 よくある質問

### Q: テストを書くときはどうすればいい？

**A:** `/docs/guides/testing_guide.md` を必ず読んでください。以下の判断が必要です:
- Mock を使うべきか、実DB を使うべきか？
- どの fixture を使うべきか？（db_test, test_config, mock_repository）
- factory-boy を使うべきか？

### Q: デコレータの使い方がわからない

**A:** `/docs/guides/decorators/README.md` を読んでください。以下の理解が必要です:
- Optional Result Pattern とは？
- Signature Modification Pattern とは？
- 各デコレータのパラメータは？

### Q: repom との関係は？

**A:** fast-domain は repom を基盤としています:
- BaseModel を継承してモデルを定義
- Repository を使ってCRUD操作
- create_test_fixtures() でテスト環境構築

### Q: Transaction Rollback とは？

**A:** `/docs/guides/testing_guide.md` を読んでください。repom が提供するテスト分離パターンです:
- テスト開始時に Transaction を開始
- テスト終了時に Rollback
- テスト間でデータが残らない

### Q: factory-boy はいつ使う？

**A:** `/docs/guides/testing_guide.md` を読んでください。以下の場合に使います:
- 複数のテストデータが必要
- ランダムなデータが必要
- データのバリエーションが必要

### Q: カバレッジが下がった

**A:** 新機能のテストが不足している可能性があります:
1. Unit Tests を追加（Mock）
2. Integration Tests を追加（実DB）
3. カバレッジレポートを確認（`htmlcov/index.html`）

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
poetry run pytest tests/unit_tests/test_decorators.py -v

# 特定のテスト
poetry run pytest tests/unit_tests/test_decorators.py::test_create_endpoint -v

# カバレッジなし（高速）
poetry run pytest --no-cov

# 失敗時に即座に停止
poetry run pytest -x
```

## 🎨 コーディングスタイル

- **Black**: コードフォーマッタ
- **isort**: import 整理
- **Flake8**: リンター
- **mypy**: 型チェック（将来的に導入予定）

## 🚀 タスク管理

### Issue管理

- **Active**: `docs/issue/active/` - 進行中のIssue
- **Completed**: `docs/issue/completed/` - 完了したIssue

### Issue完了時の手順

1. すべての完了基準を満たす
2. 全テストが成功する
3. カバレッジを維持する
4. Issue ファイルを更新（完了日、状態）
5. `docs/issue/completed/` に移動

## 🎓 学習リソース

### 内部ドキュメント

1. **[Testing Guide](/docs/guides/testing_guide.md)** ⭐ 最重要
2. **[Decorators Guide](/docs/guides/decorators/README.md)** ⭐ 最重要
3. **[Architecture Vision](/docs/guides/architecture_vision.md)**

### 外部リソース

- [repom README](../../submod/repom/README.md)
- [repom Testing Guide](../../submod/repom/docs/guides/testing_guide.md)
- [factory-boy Documentation](https://factoryboy.readthedocs.io/)
- [pytest Documentation](https://docs.pytest.org/)
- [FastAPI Documentation](https://fastapi.tiangolo.com/)

## 📝 まとめ

### エージェントとして覚えておくべきこと

1. **テストコードを書く前に `/docs/guides/testing_guide.md` を必ず読む**
2. **デコレータを使う前に `/docs/guides/decorators/README.md` を必ず読む**
3. Mock と実DB の使い分けを理解する
4. Transaction Rollback パターンを理解する
5. Optional Result Pattern を理解する
6. repom への依存を理解する
7. カバレッジを維持する（65%以上）
8. テストファーストで開発する

### 作業開始時のチェックリスト

- [ ] 関連ドキュメントを読んだ？
- [ ] テスト戦略を決めた？（Mock or 実DB）
- [ ] Fixtures を理解した？
- [ ] Optional Result Pattern を理解した？
- [ ] repom の機能を理解した？

---

**最終更新:** 2025-01-18  
**プロジェクトバージョン:** 0.1.0  
**テストカバレッジ:** 74%  
**テスト数:** 202テスト（単体169 + 統合30 + スキップ3）
