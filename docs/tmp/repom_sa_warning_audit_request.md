# repom向け連携資料: `sys.modules` 操作と SQLAlchemy SAWarning 再発防止の点検依頼

**作成日**: 2026-03-08
**作成元**: fast-domain
**目的**: repom 側テストでの `sys.modules` 操作が将来的に SQLAlchemy の重複クラス登録 warning を誘発しないか、同観点で点検・必要修正を依頼する

## 1. 背景（fast-domain側で実際に発生した事象）

fast-domain の全体テスト実行時、以下の warning が発生していました。

- `SAWarning: This declarative base already contains a class with the same class name and module name ...`
- 対象モデル: `tests.fixtures.test_models.user.User`, `tests.fixtures.test_models.product.Product`

### fast-domain側での原因

`sys.modules` から `tests.fixtures.test_models.*` を削除した後に同じモデルを再 import し、
SQLAlchemy declarative registry に同名クラスが再登録される経路ができていたため。

### fast-domain側での対応

`tests/integration_tests/test_model_auto_import_integration.py` の `sys.modules` クリア処理を削除。
その結果、以下で warning が再現しなくなったことを確認済み。

```bash
poetry run pytest tests/integration_tests/test_model_auto_import_integration.py tests/unit_tests/test_model_auto_import.py -q
```

および全体テスト:

```bash
poetry run pytest
```

## 2. repom側への依頼趣旨

今回の warning 自体は fast-domain 側で解消済みです。
ただし、同種リスク（`sys.modules` 操作 + モデル再 import）を防ぐ観点で、
`submod/repom/tests/**` に存在する `sys.modules` 削除/上書きテストを点検していただきたいです。

## 3. repom側で点検してほしい候補（fast-domainリポジトリ内 submodule 時点）

以下は `submod/repom/tests/**` で `sys.modules` を直接削除している代表箇所です。

- `submod/repom/tests/behavior_tests/test_circular_import.py`
- `submod/repom/tests/behavior_tests/test_circular_import_solutions.py`
- `submod/repom/tests/behavior_tests/test_type_checking_detailed.py`
- `submod/repom/tests/behavior_tests/test_type_checking_import_order.py`

補足:
- 上記は即不具合という意味ではなく、今回の fast-domain 事象と同種の再登録経路が入り得るかの確認対象です。
- 一部テストでは `BaseModel.metadata.clear()` を併用していますが、mapper/registry 状態との整合も合わせて確認いただきたいです。

## 4. 点検観点（提案）

1. `sys.modules` 削除対象に ORM モデルモジュールが含まれるか
2. 削除後に同一モジュールを再 import するフローがあるか
3. 2 がある場合、同名 ORM クラス再登録 warning（SAWarning）が出ないことを保証できるか
4. 必要なら、`sys.modules` 削除に依存しないテスト構成へ変更できるか

## 5. 期待する完了条件（repom側）

1. `sys.modules` 操作を行うテストの棚卸し完了
2. ORMモデル再 import による class re-registration 警告リスクの有無を判定
3. リスクありの場合は最小修正（対象テストのみ）
4. 必要なら warning を error として検出する追加テスト/実行オプションを導入

## 6. 参考（fast-domain側の検証コマンド）

局所再現確認:

```bash
poetry run pytest tests/integration_tests/test_model_auto_import_integration.py tests/unit_tests/test_model_auto_import.py -q
```

SAWarning をエラー化した確認:

```bash
poetry run pytest tests/integration_tests/test_model_auto_import_integration.py tests/unit_tests/test_model_auto_import.py tests/unit_tests/test_routes.py -q -W error::sqlalchemy.exc.SAWarning
```

---

必要であれば、fast-domain 側修正差分（`sys.modules` クリア削除）を最小再現サンプルとして別途共有します。
