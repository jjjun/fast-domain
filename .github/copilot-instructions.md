# GitHub Copilot Instructions for fast-domain

## プロジェクト概要

fast-domain は **repom** を基盤としたCRUDアプリケーションフレームワークです。デコレータベースのシンプルなAPIで、高速にドメインモデルのCRUD操作を実装できます。

## 重要なドキュメント

### 必読資料

1. **[Testing Guide](../docs/guides/testing/README.md)** ⭐ 最重要
   - テスト戦略（Unit Tests vs Integration Tests）
   - Fixtures ガイド（db_test, test_config, auth_client_factory）
   - Factory ガイド（factory-boy の使い方）
   - ベストプラクティス（Mock vs 実DB）
   - 関連資料: `docs/guides/testing/` 配下（`basic_testing.md`, `async_testing.md`）

2. **[Decorators Guide](../docs/guides/decorators/README.md)**
   - デコレータの概要と使い方
   - Optional Result Pattern
   - Signature Modification Pattern

3. **[Config Hook Guide](../docs/guides/config_hook.md)**
   - `FastDomainConfig` 生成後に `CONFIG_HOOK` が適用される流れ
   - `src/fast_domain/config_hook.py` による fast-domain / repom 設定統合
   - `router_paths`, `lifecycle_hooks`, `data_path`, `auth`, `arq`, `tasks` の決定箇所

4. **[repom Config Hook Guide](../submod/repom/docs/guides/features/config_hook_guide.md)**
   - `CONFIG_HOOK` の基盤仕様
   - `module:function` 形式と `return config` の要件

5. **[Architecture Vision](../docs/guides/architecture_vision.md)**
   - プロジェクトの設計思想
   - 将来の拡張計画

### デコレータ個別資料

- [list_endpoint](../docs/guides/decorators/list_endpoint.md) - リスト取得
- [read_endpoint](../docs/guides/decorators/read_endpoint.md) - 単一取得
- [create_endpoint](../docs/guides/decorators/create_endpoint.md) - 作成
- [update_endpoint](../docs/guides/decorators/update_endpoint.md) - 更新
- [delete_endpoint](../docs/guides/decorators/delete_endpoint.md) - 削除

## コーディングガイドライン

### テストコードを書くとき

**必ず `../docs/guides/testing/README.md` を参照してください。**

重要なポイント:
- Mock を使うべきか実DB を使うべきか判断する
- Transaction Rollback パターンを理解する
- factory-boy の build() と build_batch() の使い分け
- db_test と test_config と auth_client_factory の使い分けを理解する

### デコレータを使うとき

**必ず `../docs/guides/decorators/README.md` を参照してください。**

重要なポイント:
- Optional Result Pattern を理解する
- Signature Modification Pattern を理解する
- 各デコレータの個別ドキュメントを確認する

### 設定処理・`config_hook` を扱うとき

**必ず `../docs/guides/config_hook.md` を参照してください。**

あわせて、基盤仕様として `../submod/repom/docs/guides/features/config_hook_guide.md` を参照してください。

重要なポイント:
- 最終的な設定値は `config.py` ではなく `CONFIG_HOOK` 適用後に確定する
- `router_paths`, `lifecycle_hooks`, `data_path` は hook の影響を受ける
- fast-domain の認証、Invoke、Arq の有効化は標準 hook に依存する
- 設定変更時は `src/fast_domain/config.py` と `src/fast_domain/config_hook.py` を分けて読む

## プロジェクト構造

```
fast-domain/
├── src/fast_domain/          # 本体コード
│   ├── decorators.py         # デコレータ API
│   ├── routes.py             # ルーティング
│   ├── config.py             # 設定管理
│   ├── endpoints/            # エンドポイント実装
│   ├── auth/                 # 認証関連
│   ├── arq/                  # Arq/Redis 連携
│   ├── files/                # ファイル機能
│   └── invoke/               # invoke 連携
├── tests/                    # テストコード
│   ├── unit_tests/           # 単体テスト（Mock）
│   ├── integration_tests/    # 統合テスト（実DB）
│   ├── factories.py          # factory-boy
│   └── conftest.py           # pytest fixtures
├── docs/                     # ドキュメント
│   ├── guides/               # ガイド
│   └── issue/                # Issue管理
└── submod/repom/             # repom submodule
```

## 依存関係

- **repom**: BaseModel / BaseModelAuto, BaseRepository / AsyncBaseRepository, FilterParams, Transaction Rollback
- **FastAPI**: Web フレームワーク
- **SQLAlchemy**: ORM
- **pytest**: テストフレームワーク
- **factory-boy**: テストデータ生成

## よくある質問

### Q: テストを書くときはどうすればいい？

**A:** `../docs/guides/testing/README.md` を必ず読んでください。Mock と実DB の使い分けが重要です。

### Q: デコレータの使い方がわからない

**A:** `../docs/guides/decorators/README.md` を読んでください。各デコレータの個別ドキュメントもあります。

### Q: repom との関係は？

**A:** fast-domain は repom を基盤としています。repom の BaseModel / BaseModelAuto、BaseRepository / AsyncBaseRepository、FilterParams、create_test_fixtures() を使います。

### Q: テストが失敗する

**A:** Transaction Rollback が正しく動作しているか確認してください。詳細は `../docs/guides/testing/README.md` を参照。

## 開発の流れ

1. **要件確認** → `../docs/guides/` を確認
2. **テスト設計** → `../docs/guides/testing/README.md` を参照
3. **設定確認** → 設定処理を触る場合は `../docs/guides/config_hook.md` と `../submod/repom/docs/guides/features/config_hook_guide.md` を参照
4. **実装** → デコレータを使う場合は `../docs/guides/decorators/` を参照
5. **テスト実行** → `poetry run pytest`
6. **カバレッジ確認** → `htmlcov/index.html`

## 注意事項

- **必ず testing/README.md を読んでからテストを書く**
- **必ず decorators/ を読んでからデコレータを使う**
- **必ず config_hook ガイドを読んでから設定処理を判断する**
- repom への依存を理解する
- Transaction Rollback パターンを理解する
- Optional Result Pattern を理解する

---

**最終更新:** 2026-03-08
