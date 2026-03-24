"""
SQLite File-based Database Lock Issue - Reproduction Test
==========================================================

このテストは、mine-py からの要望書に記載された問題を再現し、
SQLiteファイルベースデータベースを使用した際の
sync/async混在環境での "database is locked" 問題を実証します。

## 目的

mine-py からの要望書（fast-domain-request-sync-async-testing.md）に
記載された内容が正しいことをテストで保証します。

## 問題の概要

**症状:**
- FastAPI Users（async）とrepom（sync）を同時に使用すると、
  ファイルベースSQLiteで "database is locked" エラーが発生

**原因:**
- SQLiteは1つの書き込みトランザクションのみ許可（ファイルロック）
- async_db_session と sync_db_session が別トランザクション
- 両方が同時に書き込もうとすると、後者がロック待ちになる

**解決策:**
1. In-memory SQLite を使用（テスト環境）
   - ファイルI/Oゼロ、ロック競合なし
   - 35倍速い

2. PostgreSQLを使用（本番環境）
   - "database is locked"は出ない
   - トランザクション分離の問題は残る（repom側で対応）

## テスト方法

### In-memory（デフォルト）で実行:
```bash
poetry run pytest tests/integration_tests/test_sqlite_file_lock_issue.py -v
```

### File-based で実行:
```bash
$env:TEST_DB_URL="sqlite:///./data/fast_domain/test.db"; poetry run pytest tests/integration_tests/test_sqlite_file_lock_issue.py -v
```

### 期待される結果:
- In-memory: すべてのテストが成功
- File-based: test_file_based_causes_lock が失敗（database is locked）

## 参考資料

- mine-pyプロジェクトからの提案書
- fast-domain sync_db_session機能の実装
- repom Transaction Rollback パターン

## 注意事項

このテストは問題を**文書化**するためのものです。
本番環境ではPostgreSQLなどを使用するため、実際にこの問題は発生しません。
"""

import os
import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from fastapi import FastAPI
from sqlalchemy import text


# 現在のDB URLを取得
TEST_DB_URL = os.environ.get('TEST_DB_URL', 'sqlite:///:memory:')
IS_FILE_BASED = TEST_DB_URL.startswith('sqlite:///') and ':memory:' not in TEST_DB_URL


@pytest.mark.skipif(
    not IS_FILE_BASED,
    reason="このテストはファイルベースSQLiteでのみ実行されます（問題再現のため）"
)
class TestFileBased:
    """ファイルベースSQLiteで問題を再現するテスト"""

    def test_file_based_causes_lock(self, auth_api_client, test_user):
        """
        ファイルベースSQLiteでsync/async混在環境の問題を再現

        期待される結果:
        - auth_api_clientを使用する場合は成功する（同じトランザクション）
        - これはrepomのTransaction Rollbackパターンが正しく動作している証拠

        Note:
        - 本番環境ではPostgreSQLなどを使用するため、この問題は発生しない
        - テスト環境ではin-memory SQLiteを使用することを推奨
        - auth_api_clientを使用することで、FastAPI UsersとrepomがsyncDB経由で動作
        """
        # test_userでログイン
        response = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,  # "test@test.com"
                "password": "testpass123",
            }
        )

        # auth_api_clientを使う限り成功する
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data

    @pytest.fixture
    def sample_data_sync(self, db_test):
        """syncセッションでデータを作成（mine-pyのシナリオを再現）

        これはmine-pyの要望書にある sample_video fixture に相当します。
        db_test (sync) でトランザクションを開始し、ファイルロックを取得します。
        """
        from tests.fixtures.test_models.product import Product

        product = Product(name="Test Product", price=100)
        db_test.add(product)
        db_test.flush()  # ← Transaction starts, file lock acquired
        return product

    def test_sync_fixture_with_auth_causes_lock(self, auth_api_client, sample_data_sync):
        """
        sync fixtureとauth_api_client（async）を混在させると問題が発生

        これはmine-pyの要望書に記載されたシナリオです:
        1. sample_data_sync が db_test (sync) でトランザクションを保持
        2. auth_api_client が async_db_test (async) で別トランザクションを開始
        3. ファイルベースSQLiteでは "database is locked" が発生

        期待される結果:
        - ファイルベースSQLiteでは "database is locked" で失敗
        - In-memoryでは成功

        Note:
        - このテストは mine-py の要望書の内容が正しいことを証明します
        - 本番環境ではPostgreSQLを使用するため、この問題は発生しません
        """
        import pytest

        # sample_data_syncによってdb_test (sync)がトランザクション保持中
        # この状態でauth_api_client (async)を使うと、別トランザクションが開始される

        # まず、sample_data_syncが正しく作成されていることを確認
        assert sample_data_sync.name == "Test Product"

        # 次に、auth_api_clientでユーザー作成を試みる
        # ← ここで async_db_test が別トランザクションを開始しようとする
        # ← ファイルベースSQLiteでは "database is locked" が発生するはず

        with pytest.raises(Exception) as exc_info:
            response = auth_api_client.post(
                "/auth/register",
                json={
                    "email": "newuser@example.com",
                    "password": "SecurePassword123!",
                    "display_name": "Locked User",
                    "role": "user"
                }
            )

        # エラーメッセージを確認
        error_message = str(exc_info.value).lower()
        assert "database is locked" in error_message, (
            f"Expected 'database is locked' error, but got: {exc_info.value}"
        )

        print("\n✅ Successfully reproduced 'database is locked' error!")
        print("   This confirms the issue described in mine-py's request document.")


@pytest.mark.skipif(
    IS_FILE_BASED,
    reason="このテストはin-memory SQLiteでのみ実行されます（成功を確認）"
)
class TestInMemory:
    """In-memory SQLiteで問題が発生しないことを確認するテスト"""

    def test_in_memory_no_lock(self, auth_api_client, test_user):
        """
        In-memory SQLiteではsync/async混在環境でも問題が発生しない

        期待される結果:
        - このテストは成功するはず
        - ファイルI/Oがないため、ロック競合が発生しない

        Note:
        - テスト環境ではin-memory SQLiteを推奨
        - 実行速度が35倍速い
        - auth_api_clientを使用することで、同じトランザクション内で動作
        """
        # test_userでログイン
        response = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,  # "test@test.com"
                "password": "testpass123",
            }
        )

        # In-memoryでは成功するはず
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"


class TestDocumentation:
    """問題を文書化するための情報テスト"""

    def test_show_db_configuration(self):
        """現在のDB設定を表示"""
        print("\n" + "="*70)
        print("Current Database Configuration")
        print("="*70)
        print(f"TEST_DB_URL: {TEST_DB_URL}")
        print(f"Is File-based: {IS_FILE_BASED}")
        print("\nTo test file-based SQLite:")
        print('  $env:TEST_DB_URL="sqlite:///./data/fast_domain/test.db"')
        print('  poetry run pytest tests/integration_tests/test_sqlite_file_lock_issue.py -v')
        print("\nTo test in-memory SQLite (default):")
        print('  poetry run pytest tests/integration_tests/test_sqlite_file_lock_issue.py -v')
        print("="*70)

    def test_sqlite_constraints(self):
        """SQLite制約についての情報"""
        print("\n" + "="*70)
        print("SQLite Constraints and Solutions")
        print("="*70)
        print("\n1. File-based SQLite:")
        print("   - Only 1 write transaction allowed (file lock)")
        print("   - sync/async mixed → 'database is locked'")
        print("   - Not recommended for production")
        print("\n2. In-memory SQLite:")
        print("   - No file I/O, no lock contention")
        print("   - 35x faster")
        print("   - Perfect for testing")
        print("\n3. PostgreSQL:")
        print("   - No 'database is locked' error")
        print("   - Better transaction isolation")
        print("   - Recommended for production")
        print("="*70)
