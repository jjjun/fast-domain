"""Integration tests for create_db_test_users() helper.

Repository から User を参照するテストケースを検証。
"""

import pytest_asyncio

from fast_domain.testing import (
    create_db_test_users,
    create_db_test_users_sync,
    create_test_user_with_role,
)


class TestCreateDbTestUsers:
    """create_db_test_users() のテスト"""

    async def test_create_default_users(self, async_db_test):
        """デフォルトパラメータでユーザーを作成"""
        users = await create_db_test_users(async_db_test)

        # 3人のユーザーが作成される
        assert len(users) == 3

        # 各ユーザーの検証
        for i, user in enumerate(users, start=1):
            assert user.id is not None
            assert user.email == f"user{i}@test.com"
            assert user.role == "user"
            assert user.is_active is True
            assert user.is_superuser is False
            assert user.is_verified is True
            assert user.hashed_password is not None

    async def test_create_custom_count(self, async_db_test):
        """カスタムユーザー数で作成"""
        users = await create_db_test_users(async_db_test, count=5)

        assert len(users) == 5
        for user in users:
            assert user.id is not None
            assert user.email.endswith("@test.com")

    async def test_create_admin_users(self, async_db_test):
        """管理者ユーザーを作成"""
        users = await create_db_test_users(
            async_db_test,
            count=2,
            role="admin",
            email_prefix="admin",
        )

        assert len(users) == 2
        for i, user in enumerate(users, start=1):
            assert user.email == f"admin{i}@test.com"
            assert user.role == "admin"

    async def test_create_custom_domain(self, async_db_test):
        """カスタムドメインで作成"""
        users = await create_db_test_users(
            async_db_test,
            count=2,
            email_domain="example.com",
        )

        assert len(users) == 2
        for user in users:
            assert user.email.endswith("@example.com")

    async def test_create_lowercases_mixed_case_email(self, async_db_test):
        """mixed-case の prefix / domain でも小文字で保存される"""
        users = await create_db_test_users(
            async_db_test,
            count=2,
            email_prefix="Mixed_User",
            email_domain="Example.COM",
        )

        assert [user.email for user in users] == [
            "mixed_user1@example.com",
            "mixed_user2@example.com",
        ]

    async def test_password_is_hashed(self, async_db_test):
        """パスワードがハッシュ化されている"""
        users = await create_db_test_users(
            async_db_test,
            count=1,
            password="mypassword123",
        )

        user = users[0]
        # ハッシュ化されているので、プレーンテキストとは異なる
        assert user.hashed_password != "mypassword123"
        # argon2 のハッシュ形式
        assert len(user.hashed_password) > 50


class TestUserRepositoryIntegration:
    """Repository から User を参照するテスト（async セッションのみ使用）"""

    @pytest_asyncio.fixture
    async def test_users(self, async_db_test):
        """Repository から参照可能なテストユーザー"""
        return await create_db_test_users(async_db_test, count=3)

    async def test_users_are_accessible_from_async_query(self, test_users, async_db_test):
        """async query から User が参照できる"""
        from sqlalchemy import select

        from fast_domain.auth.models import User

        # async query で User を取得
        result = await async_db_test.execute(select(User))
        users = result.scalars().all()

        # ✅ test_users と同じセッションなので参照できる
        assert len(users) == 3
        for user in users:
            assert user.email.endswith("@test.com")


class TestSessionIsolation:
    """セッション分離のテスト"""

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

        # テスト終了後は自動的にロールバックされる（次のテストで確認）

    async def test_users_were_rolled_back(self, async_db_test):
        """前のテストのユーザーがロールバックされている"""
        from sqlalchemy import select

        from fast_domain.auth.models import User

        # 前のテストで作成されたユーザーは存在しない
        result = await async_db_test.execute(select(User))
        users = result.scalars().all()
        assert len(users) == 0  # Transaction Rollback により消えている


class TestMultipleTestUsersFixtures:
    """複数の test_users フィクスチャを使うテスト"""

    @pytest_asyncio.fixture
    async def admin_users(self, async_db_test):
        """管理者ユーザー"""
        return await create_db_test_users(
            async_db_test,
            count=2,
            role="admin",
            email_prefix="admin",
        )

    @pytest_asyncio.fixture
    async def regular_users(self, async_db_test):
        """通常ユーザー"""
        return await create_db_test_users(
            async_db_test,
            count=3,
            role="user",
            email_prefix="user",
        )

    async def test_multiple_user_groups(self, admin_users, regular_users, async_db_test):
        """複数のユーザーグループを同時に使用"""
        from sqlalchemy import select

        from fast_domain.auth.models import User

        # 全ユーザーを取得
        result = await async_db_test.execute(select(User))
        all_users = result.scalars().all()

        # 2 + 3 = 5人のユーザーが存在
        assert len(all_users) == 5

        # 管理者ユーザーを確認
        result = await async_db_test.execute(select(User).where(User.role == "admin"))
        admins = result.scalars().all()
        assert len(admins) == 2
        for admin in admins:
            assert admin.email.startswith("admin")

        # 通常ユーザーを確認
        result = await async_db_test.execute(select(User).where(User.role == "user"))
        users = result.scalars().all()
        assert len(users) == 3
        for user in users:
            assert user.email.startswith("user")


class TestCreateDbTestUsersSync:
    """create_db_test_users_sync() のテスト（同期版）"""

    def test_create_default_users(self, db_test):
        """デフォルトパラメータでユーザーを作成（sync）"""
        users = create_db_test_users_sync(db_test)

        # 3人のユーザーが作成される
        assert len(users) == 3

        # 各ユーザーの検証
        for i, user in enumerate(users, start=1):
            assert user.id is not None
            assert user.email == f"user{i}@test.com"
            assert user.role == "user"
            assert user.is_active is True
            assert user.is_superuser is False
            assert user.is_verified is True
            assert user.hashed_password is not None

    def test_create_custom_count(self, db_test):
        """カスタムユーザー数で作成（sync）"""
        users = create_db_test_users_sync(db_test, count=5)

        assert len(users) == 5
        for user in users:
            assert user.id is not None
            assert user.email.endswith("@test.com")

    def test_create_admin_users(self, db_test):
        """管理者ユーザーを作成（sync）"""
        users = create_db_test_users_sync(
            db_test,
            count=2,
            role="admin",
            email_prefix="admin",
        )

        assert len(users) == 2
        for i, user in enumerate(users, start=1):
            assert user.email == f"admin{i}@test.com"
            assert user.role == "admin"

    def test_create_custom_domain(self, db_test):
        """カスタムドメインで作成（sync）"""
        users = create_db_test_users_sync(
            db_test,
            count=2,
            email_domain="example.com",
        )

        assert len(users) == 2
        for user in users:
            assert user.email.endswith("@example.com")

    def test_create_lowercases_mixed_case_email(self, db_test):
        """mixed-case の prefix / domain でも小文字で保存される（sync）"""
        users = create_db_test_users_sync(
            db_test,
            count=2,
            email_prefix="Mixed_User",
            email_domain="Example.COM",
        )

        assert [user.email for user in users] == [
            "mixed_user1@example.com",
            "mixed_user2@example.com",
        ]

    def test_password_is_hashed(self, db_test):
        """パスワードがハッシュ化されている（sync）"""
        users = create_db_test_users_sync(
            db_test,
            count=1,
            password="mypassword123",
        )

        user = users[0]
        # ハッシュ化されているので、プレーンテキストとは異なる
        assert user.hashed_password != "mypassword123"
        # argon2 のハッシュ形式
        assert len(user.hashed_password) > 50

    def test_users_accessible_from_same_session(self, db_test):
        """同じセッションからユーザーが参照できる（sync）"""
        from fast_domain.auth.models import User

        # ユーザーを作成
        create_db_test_users_sync(db_test, count=3)

        # 同じセッションで query
        all_users = db_test.query(User).all()

        # ✅ 同じセッションなので参照できる
        assert len(all_users) == 3
        for user in all_users:
            assert user.email.endswith("@test.com")



def test_create_test_user_with_role_lowercases_email_for_direct_insert(shared_auth_api_client):
    auth_data = create_test_user_with_role(
        shared_auth_api_client,
        email="Direct@Example.com",
        password="SecurePassword123!",
        role="admin",
    )

    assert auth_data["user"]["email"] == "direct@example.com"
    assert auth_data["access_token"] is not None

    lower_case_login = shared_auth_api_client.post(
        "/auth/login",
        data={"username": "direct@example.com", "password": "SecurePassword123!"},
    )
    assert lower_case_login.status_code == 200


def test_create_test_user_with_role_direct_inserts_into_explicit_tenant(shared_auth_api_client):
    created = create_test_user_with_role(
        shared_auth_api_client,
        email="explicit-tenant-helper@example.com",
        role="user",
        tenant="acme",
    )

    assert created["user"]["tenant"] == "acme"
    assert created["access_token"] is None
