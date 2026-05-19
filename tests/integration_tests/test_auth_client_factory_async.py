"""Integration tests for auth_client_factory_async().

auth_client_factory_async と create_db_test_users() の組み合わせをテスト。
"""

import pytest
import pytest_asyncio

from fast_domain.testing import create_db_test_users


class TestAuthClientFactoryAsync:
    """auth_client_factory_async の基本動作テスト"""

    @pytest_asyncio.fixture
    async def test_users(self, async_db_test):
        """Async session でユーザーを作成"""
        return await create_db_test_users(async_db_test, count=3)

    def test_register_with_async_factory(self, auth_api_client_async):
        """auth_api_client_async で登録できる"""
        response = auth_api_client_async.post(
            "/auth/register",
            json={
                "email": "new@test.com",
                "password": "password123",
                "display_name": "New Async User",
            },
        )
        assert response.status_code == 201

    def test_login_with_async_factory(self, auth_api_client_async, test_users):
        """auth_api_client_async でログインできる"""
        # test_users は async_db_test で作成されている
        user = test_users[0]

        response = auth_api_client_async.post(
            "/auth/login",
            data={
                "username": user.email,
                "password": "password123",  # create_db_test_users のデフォルト
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data

    def test_me_endpoint_with_async_factory(self, auth_api_client_async, test_users):
        """auth_api_client_async で /auth/me にアクセスできる"""
        user = test_users[0]

        # ログイン
        login_response = auth_api_client_async.post(
            "/auth/login",
            data={
                "username": user.email,
                "password": "password123",
            },
        )
        assert login_response.status_code == 200
        token = login_response.json()["access_token"]

        # /auth/me にアクセス
        me_response = auth_api_client_async.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert me_response.status_code == 200
        me_data = me_response.json()
        assert me_data["email"] == user.email


class TestAuthClientFactoryAsyncWithAsyncData:
    """auth_client_factory_async と async データの統合テスト"""

    @pytest_asyncio.fixture
    async def admin_users(self, async_db_test):
        """管理者ユーザー（async）"""
        return await create_db_test_users(
            async_db_test,
            count=2,
            role="admin",
            email_prefix="admin",
        )

    @pytest_asyncio.fixture
    async def regular_users(self, async_db_test):
        """通常ユーザー（async）"""
        return await create_db_test_users(
            async_db_test,
            count=3,
            role="user",
            email_prefix="user",
        )

    @pytest.mark.asyncio
    async def test_multiple_user_groups_accessible(
        self, auth_api_client_async, admin_users, regular_users, async_db_test
    ):
        """複数のユーザーグループにアクセスできる"""
        from sqlalchemy import select

        from fast_domain.auth.models import User

        # 全ユーザーを確認（async query）
        result = await async_db_test.execute(select(User))
        all_users = result.scalars().all()

        # 2 + 3 = 5人のユーザーが存在
        assert len(all_users) == 5

        # 管理者でログイン
        admin = admin_users[0]
        login_response = auth_api_client_async.post(
            "/auth/login",
            data={
                "username": admin.email,
                "password": "password123",
            },
        )
        assert login_response.status_code == 200

        # 通常ユーザーでログイン
        user = regular_users[0]
        login_response = auth_api_client_async.post(
            "/auth/login",
            data={
                "username": user.email,
                "password": "password123",
            },
        )
        assert login_response.status_code == 200


class TestAuthClientFactoryAsyncTransactionIsolation:
    """Transaction Rollback のテスト"""

    @pytest_asyncio.fixture
    async def test_users(self, async_db_test):
        """テストユーザー"""
        return await create_db_test_users(async_db_test, count=2)

    @pytest.mark.asyncio
    async def test_users_rollback_after_test(self, async_db_test):
        """テスト終了後、ユーザーがロールバックされる"""
        from sqlalchemy import select

        from fast_domain.auth.models import User

        # テスト前にユーザー数を確認（空のはず）
        result_before = await async_db_test.execute(select(User))
        users_before = result_before.scalars().all()
        assert len(users_before) == 0  # Transaction Rollback により空

        # ユーザーを作成
        await create_db_test_users(async_db_test, count=2)

        # テスト中は存在する
        result_during = await async_db_test.execute(select(User))
        users_during = result_during.scalars().all()
        assert len(users_during) == 2

    @pytest.mark.asyncio
    async def test_users_were_rolled_back(self, async_db_test):
        """前のテストのユーザーがロールバックされている"""
        from sqlalchemy import select

        from fast_domain.auth.models import User

        # 前のテストで作成されたユーザーは存在しない
        result = await async_db_test.execute(select(User))
        users = result.scalars().all()
        assert len(users) == 0  # Transaction Rollback により消えている
