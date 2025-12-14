# Issue #009: 認証統合テストの async/sync 非互換性問題

## ステータス
- **作成日**: 2025-12-14
- **完了日**: 2025-12-14
- **優先度**: 低（Phase 1 は単体テストでカバー済み）
- **複雑度**: 高（インフラストラクチャの変更が必要）
- **状態**: ✅ 完了（repom に async_db_test を追加、全131テスト成功、ドキュメント更新完了）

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

- [x] 統合テストが `async_db_test` fixture で動作する
- [x] 全ての認証フローが検証される
- [x] Transaction Rollback によるテスト分離が機能する
- [x] 既存の repom パターンとの整合性が保たれる

## ✅ 解決方法（実装済み）

### Option A を採用: repom に async Session サポートを追加

**実装内容:**

1. **repom に `create_async_test_fixtures()` を追加**
   - `async_db_engine`: session スコープで async engine を作成
   - `async_db_test`: 各テストで async Transaction Rollback
   - `convert_to_async_uri()`: sync URI → async URI 変換

2. **fast-domain の conftest.py を更新**
   ```python
   from repom.testing import create_async_test_fixtures
   
   # async 版（FastAPI Users 用）
   async_db_engine, async_db_test = create_async_test_fixtures()
   ```

3. **test_auth_integration.py を async 対応**
   - 全テストメソッドに `@pytest.mark.asyncio` を追加
   - `auth_enabled_client` fixture で `async_db_test` を使用
   - FastAPI Users に async Session を提供

4. **依存関係の追加**
   ```bash
   poetry add aiosqlite  # v0.22.0
   ```

### 実装結果

**テスト結果: 131/131 成功（100%）**
- 認証統合テスト: 9/9 成功（✅ 以前は 2/9）
- 既存テスト: 122/122 成功（変更なし）
- 実行時間: 3.00秒

**技術的成果:**
- ✅ FastAPI Users の async Session 要求に対応
- ✅ Transaction Rollback パターンを維持
- ✅ 既存の同期テストに影響なし
- ✅ テスト分離が正しく動作
- ✅ 高速実行を維持（3秒）

### repom への貢献

repom に以下の機能を追加しました：
- `create_async_test_fixtures()` 関数
- `convert_to_async_uri()` ヘルパー
- async Transaction Rollback パターン
- SQLite + aiosqlite サポート
- PostgreSQL + asyncpg サポート（準備済み）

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
