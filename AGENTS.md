# AI Agent Instructions for fast-domain

## プロジェクト概要

fast-domain は **repom** を基盤としたCRUDアプリケーションフレームワークです。デコレータベースのシンプルなAPIで、高速にドメインモデルのCRUD操作を実装できます。

## 🎯 最優先ドキュメント

### テストコードに関する作業を行う場合

**必ず `docs/guides/testing/README.md` を最初に読んでください。**

あわせて、`docs/guides/testing/` 配下（`basic_testing.md`, `async_testing.md`）も必要に応じて参照してください。

このガイドには以下の重要な情報があります:
- テストの階層構造（Unit Tests vs Integration Tests）
- Fixtures の使い分け（db_test, test_config, auth_client_factory）
- factory-boy の使い方（build(), build_batch()）
- Mock と実DB の使い分け基準
- Transaction Rollback パターンの理解
- ベストプラクティスとサンプルコード

**testing/README.md を読まずにテストコードを書かないでください。**

### 設定処理・`config_hook` に関する作業を行う場合

**必ず `docs/guides/config_hook.md` を最初に読んでください。**

あわせて、基盤仕様として `submod/repom/docs/guides/features/config_hook_guide.md` を参照してください。

このガイドには以下の重要な情報があります:
- `FastDomainConfig` 生成後に `CONFIG_HOOK` が適用される流れ
- `src/fast_domain/config_hook.py` が fast-domain / repom の設定をどう統合しているか
- `router_paths`, `lifecycle_hooks`, `data_path`, `auth`, `arq`, `tasks` がどこで決まるか
- 「`config.py` だけでは最終設定を判断できない」こと

**config_hook 関連の変更を行う前に、このガイドを読まずに判断しないでください。**

### 新機能追加に関する作業を行う場合

**必ず `docs/guides/feature/feature_declaration_guide.md` を最初に読んでください。**

このガイドには以下の重要な情報があります:
- Feature Declaration とは何か（設計思想）
- `FeatureDeclaration` の構造と各フィールドの役割
- Static route vs Dynamic route の使い分け（`router_path` vs `router_path_attr` など）
- `get_router_paths()`, `get_task_packages()`, `get_model_locations()` の仕組み
- マージ規則（手動 → 自動 → 重複排除）の詳細
- **新機能をfastdomainに追加する手順と実装例**

**新機能を追加する前に、このガイドを必ず読んでください。**

### デコレータに関する作業を行う場合

**必ず `docs/guides/decorators/README.md` を最初に読んでください。**

このガイドには以下の重要な情報があります:
- デコレータの概要と使い方
- Optional Result Pattern の説明
- Signature Modification Pattern の技術的背景
- 各デコレータへのリンク

**decorators/README.md を読まずにデコレータを使用しないでください。**

### アセット機能に関する作業を行う場合

**必ず `docs/guides/assets/README.md` を最初に読んでください。**

あわせて、`docs/guides/assets/` 配下（`usage.md`, `configuration.md`, `api_and_lifecycle.md`）も必要に応じて参照してください。

このガイドには以下の重要な情報があります:
- アセット機能の責務と対象外
- 現在サポートされているアセット種別
- `DELETE`, restore, purge の意味の違い
- 重複防止のための identity ルール
- `src/fast_domain/assets/` 配下の主要コンポーネント

**assets/README.md を読まずにアセット機能の仕様を判断しないでください。**

## 📚 ドキュメント構造

```
docs/
├── guides/
│   ├── testing/
│   │   ├── README.md                 ⭐ テスト関連はまずこれを読む
│   │   ├── basic_testing.md
│   │   └── async_testing.md
│   ├── architecture_vision.md        # プロジェクトの設計思想
│   ├── lifecycle_hooks_guide.md
│   ├── config_hook.md                # 実行時設定カスタマイズ
│   ├── feature/
│   │   ├── README.md                 ⭐ 機能追加はまずこれを読む
│   │   └── feature_declaration_guide.md
│   ├── assets/
│   │   ├── README.md                 ⭐ アセット関連はまずこれを読む
│   │   ├── usage.md
│   │   ├── configuration.md
│   │   └── api_and_lifecycle.md
│   ├── arq/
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
│   ├── decorators.py         # デコレータ API
│   ├── routes.py             # ルーティング
│   ├── config.py             # 設定管理
│   ├── endpoints/            # エンドポイント実装
│   ├── auth/                 # 認証関連
│   ├── arq/                  # Arq/Redis 連携
│   ├── assets/               # アセット機能
│   ├── files/                # ファイル機能
│   └── invoke/               # invoke 連携
├── tests/                    # テストコード
│   ├── unit_tests/           # 単体テスト（Mock中心）
│   ├── integration_tests/    # 統合テスト（実DB/実サービス）
│   ├── fixtures/
│   │   └── test_models/
│   ├── factories.py          # factory-boy（Task, User, Product）
│   └── conftest.py           # pytest fixtures
├── docs/                     # ドキュメント
├── data/fast_domain/         # 実行時データ
└── submod/repom/             # repom submodule
```

## 🧪 テスト戦略

### 現在のテスト状況

- テスト数・カバレッジは継続的に変動するため、固定値を前提にしない
- 最新状態は必ずローカルで確認する
   - `poetry run pytest -q`
   - `poetry run pytest --cov`

### テストの種類

1. **Unit Tests（単体テスト）** - `tests/unit_tests/`
   - Mock を使用
   - DB依存を排除
   - 高速実行
   - デコレータのロジックをテスト

2. **Integration Tests（統合テスト）** - `tests/integration_tests/`
   - 実DBを使用（SQLite in-memory）
   - Transaction Rollback で分離
   - Unit Test より低速
   - CRUD操作の実際の動作をテスト

### 重要な判断基準

**Mock を使うべき場合:**
- デコレータのロジックテスト
- エラーハンドリングのテスト
- 外部依存がある場合

**実DB を使うべき場合:**
- CRUD操作の動作検証
- Transaction の動作確認
- データベース制約のテスト

**詳細は `/docs/guides/testing/README.md` を参照してください。**

## 🏗️ 依存関係

### repom への依存

fast-domain は repom を基盤としています:
- **BaseModel / BaseModelAuto**: SQLAlchemy モデル定義とスキーマ自動生成
- **BaseRepository / AsyncBaseRepository**: sync / async の CRUD 操作と検索
- **FilterParams**: 検索パラメータの型安全な表現
- **DatabaseManager / create_test_fixtures()**: セッション管理とテスト基盤
- **Transaction Rollback**: テスト分離パターン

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
   - **必ず `/docs/guides/testing/README.md` を読む**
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

1. **必ず `/docs/guides/testing/README.md` を読む**
2. Mock と実DB の使い分けを理解する
3. Transaction Rollback パターンを理解する
4. Fixtures の使い分けを理解する

### デコレータを使う前に

1. **必ず `/docs/guides/decorators/README.md` を読む**
2. Optional Result Pattern を理解する
3. Signature Modification Pattern を理解する
4. 各デコレータの個別ドキュメントを確認する

### アセット機能を扱う前に

1. **必ず `/docs/guides/assets/README.md` を読む**
2. アセット機能の責務と対象外を理解する
3. delete / restore / purge の意味の違いを理解する
4. identity ルールと重複判定の前提を理解する
5. 必要に応じて `/docs/guides/assets/usage.md`, `/docs/guides/assets/configuration.md`, `/docs/guides/assets/api_and_lifecycle.md` を確認する

### コードを書くときの原則

- **ドキュメントファースト**: 関連ドキュメントを先に読む
- **テストファースト**: テストを先に書く
- **段階的実装**: 小さく分けて実装する
- **カバレッジ維持**: 65%以上を維持する

## 🔍 よくある質問

### Q: テストを書くときはどうすればいい？

**A:** `docs/guides/testing/README.md` を必ず読んでください。以下の判断が必要です:
- Mock を使うべきか、実DB を使うべきか？
- どの fixture を使うべきか？（db_test, test_config, auth_client_factory）
- factory-boy を使うべきか？

### Q: デコレータの使い方がわからない

**A:** `docs/guides/decorators/README.md` を読んでください。以下の理解が必要です:
- Optional Result Pattern とは？
- Signature Modification Pattern とは？
- 各デコレータのパラメータは？

### Q: repom との関係は？

**A:** fast-domain は repom を基盤としています:
- BaseModel / BaseModelAuto を継承してモデルを定義
- BaseRepository / AsyncBaseRepository を使ってCRUD操作
- FilterParams で検索パラメータを整理
- create_test_fixtures() でテスト環境構築

### Q: Transaction Rollback とは？

**A:** `docs/guides/testing/README.md` を読んでください。repom が提供するテスト分離パターンです:
- テスト開始時に Transaction を開始
- テスト終了時に Rollback
- テスト間でデータが残らない

### Q: factory-boy はいつ使う？

**A:** `docs/guides/testing/README.md` を読んでください。以下の場合に使います:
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
poetry run pytest tests/unit_tests/endpoints/test_endpoint_decorators.py -v

# 特定のテスト
poetry run pytest tests/unit_tests/endpoints/test_endpoint_decorators.py::TestCreateEndpoint::test_basic_create_without_result_param -v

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

1. **[Testing Guide](docs/guides/testing/README.md)** ⭐ 最重要
2. **[Decorators Guide](docs/guides/decorators/README.md)** ⭐ 最重要
3. **[Config Hook Guide](docs/guides/config_hook.md)** ⭐ 設定処理はまずこれ
4. **[Feature Declaration Guide](docs/guides/feature/feature_declaration_guide.md)** ⭐ 機能追加はまずこれ
5. **[repom Config Hook Guide](submod/repom/docs/guides/features/config_hook_guide.md)** ⭐ 基盤仕様
6. **[Architecture Vision](docs/guides/architecture_vision.md)**

### 外部リソース

- [repom README](submod/repom/README.md)
- [repom Repository Guide](submod/repom/docs/guides/repository/README.md)
- [repom Session Patterns](submod/repom/docs/guides/repository/repository_session_patterns.md)
- [repom Testing Guide](submod/repom/docs/guides/testing/README.md)
- [factory-boy Documentation](https://factoryboy.readthedocs.io/)
- [pytest Documentation](https://docs.pytest.org/)
- [FastAPI Documentation](https://fastapi.tiangolo.com/)

## 📝 まとめ

### エージェントとして覚えておくべきこと

1. **テストコードを書く前に `docs/guides/testing/README.md` を必ず読む**
2. **デコレータを使う前に `docs/guides/decorators/README.md` を必ず読む**
3. **設定処理を触る前に `docs/guides/config_hook.md` と `submod/repom/docs/guides/features/config_hook_guide.md` を必ず読む**
4. **新機能を追加する前に `docs/guides/feature/feature_declaration_guide.md` を必ず読む**
5. **アセット機能を触る前に `docs/guides/assets/README.md` を必ず読む**
5. Mock と実DB の使い分けを理解する
6. Transaction Rollback パターンを理解する
7. Optional Result Pattern を理解する
8. repom への依存を理解する
9. カバレッジを維持する（65%以上）
10. テストファーストで開発する

### 作業開始時のチェックリスト

- [ ] 関連ドキュメントを読んだ？
- [ ] 設定処理に関係するなら `docs/guides/config_hook.md` を読んだ？
- [ ] アセット機能に関係するなら `docs/guides/assets/README.md` を読んだ？
- [ ] テスト戦略を決めた？（Mock or 実DB）
- [ ] Fixtures を理解した？
- [ ] Optional Result Pattern を理解した？
- [ ] repom の機能を理解した？

---

**最終更新:** 2026-03-14
