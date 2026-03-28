# Issue: テスト内でDBを自動準備する運用の確立

> 履歴注記: この文書は完了当時の記録です。現行のテスト入口は `docs/guides/testing/README.md` を優先してください。

## ステータス
- **作成日**: 2026-02-04
- **完了日**: 2026-02-05
- **優先度**: 高
- **複雑度**: 中

## 問題説明
統合テスト実行時に `no such table` が発生し、User/Product などのテーブルが作成されていない。
現状は手動で `db_create` 相当の処理を行うと通るが、運用方針としては **テスト内でDBを用意する** ことが望ましい。

## 期待される動作
- テスト実行時に必要なテーブルが自動的に作成される
- 手動で `db_create` を実行しなくても統合テストが通る
- in-memory DB / Transaction Rollback パターンの標準運用と整合

## 実装計画
1. **テスト用モデルのロード経路を確認**
   - `tests/conftest.py` の `load_test_models()` が全テストで確実に実行されているか
   - `create_test_fixtures(model_loader=load_test_models)` が期待通りの順序で呼ばれているか
   - `Base.metadata.create_all()` の対象が `repom.database.Base` であることを確認

2. **テーブル作成タイミングの確認**
   - `create_test_fixtures()` 内で `Base.metadata.create_all()` が実行されることを確認
   - `reset_sqlalchemy_state` により `BaseModel.metadata.clear()` が走ってもテーブルが消えないことを確認
   - もし未作成なら、セッションスコープの fixture で明示的に `create_all()` を追加する方針を検討

3. **テスト側の利用方法を統一**
   - Repository を使うテストは必ず `session=db_test` を渡す
   - テストファイル内の独自 fixture 定義がないか確認
   - `EXEC_ENV='test'` が import 前に設定されることを確認
   - `repom.database._db_manager` を使うテストは **db_test と別エンジン**になる点を明記

4. **統合テストの対象ファイルを重点確認**
   - `tests/integration_tests/test_crud_with_real_db.py`
   - `tests/integration_tests/test_update_endpoint_internal_session.py`
   - `_db_manager` が使われるテストで、テーブル作成が行われているか確認
   - モデルロード・セッション利用パターンの逸脱がないか確認

5. **再発防止**
   - テストガイドに「テスト内でDBを作成する運用」と「_db_manager は別エンジン」である点を明記
   - 必要なら簡易のチェックテストを追加（テーブル存在確認）
   - 可能なら `_db_manager` 用のテーブル作成を fixture 化して統一

## 実施内容
- `tests/conftest.py` に `_db_manager` 用のテーブル作成フィクスチャを追加（session scope, autouse）
- 手動の `db_create` なしで統合テストが通ることを確認

## テスト計画
- `poetry run pytest tests/integration_tests/test_crud_with_real_db.py -v`
- `poetry run pytest tests/integration_tests/test_update_endpoint_internal_session.py -v`
- `poetry run pytest tests/integration_tests/ -v`

## 完了基準
- 手動の DB 作成なしで上記統合テストが成功する
- 追加の運用手順（`db_create` 実行など）が不要になる
- テストガイドの運用方針が明文化される

## 関連ドキュメント
- docs/guides/testing/README.md
- submod/repom/docs/guides/testing/README.md
