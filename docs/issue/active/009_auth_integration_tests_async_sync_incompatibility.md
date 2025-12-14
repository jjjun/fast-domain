# Issue #009: 認証統合テストの async/sync 非互換性問題

## ステータス
- **作成日**: 2025-12-14
- **優先度**: 低（Phase 1 は単体テストでカバー済み）
- **複雑度**: 高（インフラストラクチャの変更が必要）
- **状態**: 保留（Phase 2, 3 完了後に取り組む）

## 問題説明

FastAPI Users と repom の統合テストで async/sync の非互換性が発生しています。

### 技術的詳細

**FastAPI Users v13.0.0:**
- 内部で async SQLAlchemy を使用
- `SQLAlchemyUserDatabase._get_user()` が `await self.session.execute(statement)` を呼び出す（Line 189）
- async Session を必須とする

**repom の Transaction Rollback パターン:**
- `db_test` fixture が同期 Session を提供
- `sessionmaker(autocommit=False, autoflush=False)` で作成
- Transaction Rollback によるテスト分離を実現

**結果:**
```
TypeError: object ChunkedIteratorResult can't be used in 'await' expression
```

### 試行した解決策

1. **Dependency Override**: 
   - `get_user_db` を override して `db_test` を提供
   - 結果: FastAPI Users の内部 async 呼び出しで失敗

2. **HTTP Layer Testing**:
   - mine-py のパターンに従い `api_client` fixture を使用
   - 結果: FastAPI Users の内部処理で async Session が必要なため失敗

3. **カスタム async Session ラッパー**:
   - 未実施（repom の Transaction Rollback を破壊する可能性）

## 現在のテスト状況

### 単体テスト（全て成功）
- **ファイル**: `tests/unit_tests/test_auth_models.py`
- **テスト数**: 9/9 PASSED
- **カバレッジ**: User モデル、UserRole enum、has_role() メソッド
- **検証内容**:
  - ロール階層（admin > user > guest）
  - superuser 権限
  - エッジケース処理

### 統合テスト（一部失敗）
- **ファイル**: `tests/integration_tests/test_auth_integration.py`
- **テスト数**: 2/9 PASSED, 7/9 FAILED
- **成功したテスト**:
  - `test_get_current_user_without_token_fails` - DB 不要
  - `test_auth_routes_not_available_when_disabled` - DB 不要
- **失敗したテスト**（全て同じエラー）:
  - `test_register_user`
  - `test_register_duplicate_email_fails`
  - `test_login_with_valid_credentials`
  - `test_login_with_invalid_credentials_fails`
  - `test_get_current_user_with_valid_token`
  - `test_admin_can_access_admin_endpoint`
  - `test_regular_user_has_user_role`

## 期待される動作

統合テストが repom の `db_test` fixture と Transaction Rollback パターンを使用して、FastAPI Users の認証フローを検証できること。

## 実装計画（将来的に）

### Option A: repom に async Session サポートを追加
1. repom に `async_db_test` fixture を実装
2. Transaction Rollback パターンを async 対応
3. 統合テストを書き直し

**課題:**
- repom の大きな変更が必要
- 既存の同期テストへの影響
- 実装時間: 推定 8-16 時間

### Option B: FastAPI Users のモック化
1. `SQLAlchemyUserDatabase` をモック
2. 認証ロジックのみをテスト
3. 実際の DB 操作は手動テストで検証

**課題:**
- 統合テストの価値が低下
- 実際の動作との乖離リスク
- モックの保守コスト

### Option C: 別の統合テスト戦略
1. Docker で PostgreSQL を起動
2. Alembic でマイグレーション
3. pytest-asyncio で async テスト
4. Transaction Rollback を諦める

**課題:**
- repom のパターンから逸脱
- テスト環境の複雑化
- CI/CD への影響

## 完了基準

- [ ] 統合テストが `db_test` fixture で動作する
- [ ] 全ての認証フローが検証される
- [ ] Transaction Rollback によるテスト分離が機能する
- [ ] 既存の repom パターンとの整合性が保たれる

## 現在の対応方針

**Phase 1 で行ったこと:**
- ✅ 単体テストで認証ロジックを完全にカバー（9/9 テスト）
- ✅ 実装コードは完成し、commit 済み（731baa2）
- ✅ 既存テスト（99テスト）は全て成功を維持

**Phase 2, 3 での検証:**
- 実際のエンドポイントで `@require_role` デコレータを使用
- mine-py など親プロジェクトでの実運用で動作検証
- 問題が発見されれば、その時点で統合テストの必要性を再評価

**この issue の再検討タイミング:**
- Phase 2, 3 完了後
- mine-py での実運用で問題が発生した場合
- repom が async Session をサポートした場合

## 関連ドキュメント

- [Issue #008: FastAPI Users 認証機能](./008_fastapi_users_authentication.md)
- [Testing Guide](../../guides/testing_guide.md)
- [mine-py Testing Documentation](参照元: 会話履歴)
- [FastAPI Users Documentation](https://fastapi-users.github.io/fastapi-users/)
- [repom Repository](../../../submod/repom/)

## 技術メモ

### FastAPI Users の内部実装
```python
# fastapi_users_db_sqlalchemy/__init__.py:189
async def _get_user(self, statement):
    results = await self.session.execute(statement)  # ← async 必須
    return results.scalar_one_or_none()
```

### repom の db_test fixture
```python
# repom/src/repom/testing.py
@pytest.fixture
def db_test(test_config):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    
    engine = create_engine(test_config.SQLALCHEMY_DATABASE_URI)
    Session = sessionmaker(bind=engine)  # ← 同期 Session
    session = Session()
    
    # Transaction 開始
    session.begin()
    yield session
    # Rollback
    session.rollback()
```

### エラーの詳細
```
tests/integration_tests/test_auth_integration.py::TestAuthEndpoints::test_register_user
TypeError: object ChunkedIteratorResult can't be used in 'await' expression
    
    fastapi_users_db_sqlalchemy/__init__.py:189: in _get_user
        results = await self.session.execute(statement)
    E   TypeError: object ChunkedIteratorResult can't be used in 'await' expression
```

---

**次のステップ**: Phase 2（RBAC デコレータ）の実装に進み、実際の使用例で認証機能を検証する。
