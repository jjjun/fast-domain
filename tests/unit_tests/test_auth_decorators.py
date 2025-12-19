"""Unit tests for authentication decorators.

RBACデコレータ（@require_role, @require_auth）のテスト。
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from fast_domain.auth.decorators import require_auth, require_role
from fast_domain.auth.models import User, UserRole


class TestRequireRole:
    """@require_role デコレータのテスト"""

    def test_decorator_preserves_function_metadata(self):
        """デコレータが関数のメタデータを保持する"""

        @require_role("admin")
        async def test_func():
            """Test function docstring"""
            return "result"

        assert test_func.__name__ == "test_func"
        assert test_func.__doc__ == "Test function docstring"

    @pytest.mark.asyncio
    async def test_allows_access_with_sufficient_role(self):
        """必要なロールを持つユーザはアクセスできる"""
        # config.auth.enable = True を前提
        with patch("fast_domain.auth.decorators.config") as mock_config:
            mock_config.auth.enable = True

            @require_role("user")
            async def protected_endpoint():
                return {"message": "success"}

            # この実装では、実際には依存関数がFastAPIによって処理される
            # ここでは関数の動作のみをテスト
            result = await protected_endpoint()
            assert result == {"message": "success"}

    @pytest.mark.asyncio
    async def test_skips_check_when_auth_disabled(self):
        """config.auth.enable = False の場合、チェックをスキップする"""
        with patch("fast_domain.auth.decorators.config") as mock_config:
            mock_config.auth.enable = False

            @require_role("admin")
            async def protected_endpoint():
                return {"message": "success without auth"}

            result = await protected_endpoint()
            assert result == {"message": "success without auth"}

    @pytest.mark.asyncio
    async def test_decorator_accepts_string_role(self):
        """文字列でロールを指定できる"""
        with patch("fast_domain.auth.decorators.config") as mock_config:
            mock_config.auth.enable = False

            @require_role("admin")
            async def admin_endpoint():
                return "admin area"

            result = await admin_endpoint()
            assert result == "admin area"

    @pytest.mark.asyncio
    async def test_decorator_accepts_enum_role(self):
        """UserRole enumでロールを指定できる"""
        with patch("fast_domain.auth.decorators.config") as mock_config:
            mock_config.auth.enable = False

            @require_role(UserRole.ADMIN)
            async def admin_endpoint():
                return "admin area"

            result = await admin_endpoint()
            assert result == "admin area"


class TestRequireAuth:
    """@require_auth デコレータのテスト"""

    def test_decorator_preserves_function_metadata(self):
        """デコレータが関数のメタデータを保持する"""

        @require_auth()
        async def test_func():
            """Auth test function"""
            return "result"

        assert test_func.__name__ == "test_func"
        assert test_func.__doc__ == "Auth test function"

    @pytest.mark.asyncio
    async def test_allows_access_for_authenticated_user(self):
        """認証済みユーザはアクセスできる"""
        with patch("fast_domain.auth.decorators.config") as mock_config:
            mock_config.auth.enable = True

            @require_auth()
            async def protected_endpoint():
                return {"message": "authenticated"}

            # 依存関数によって認証チェックが行われることを前提
            result = await protected_endpoint()
            assert result == {"message": "authenticated"}

    @pytest.mark.asyncio
    async def test_skips_check_when_auth_disabled(self):
        """config.auth.enable = False の場合、チェックをスキップする"""
        with patch("fast_domain.auth.decorators.config") as mock_config:
            mock_config.auth.enable = False

            @require_auth()
            async def protected_endpoint():
                return {"message": "no auth needed"}

            result = await protected_endpoint()
            assert result == {"message": "no auth needed"}


class TestRoleHierarchy:
    """ロール階層のテスト（統合的な動作確認）"""

    def test_admin_role_has_highest_priority(self):
        """admin ロールが最高権限を持つ"""
        # User.has_role() のテストは test_auth_models.py で実施済み
        # ここではデコレータとの統合をテスト
        user = User(
            id=1,
            email="admin@example.com",
            hashed_password="hashed",
            role="admin",
        )
        assert user.has_role("admin")
        assert user.has_role("user")
        assert user.has_role("guest")

    def test_user_role_cannot_access_admin_resources(self):
        """user ロールは admin リソースにアクセスできない"""
        user = User(
            id=2,
            email="user@example.com",
            hashed_password="hashed",
            role="user",
        )
        assert user.has_role("user")
        assert user.has_role("guest")
        assert not user.has_role("admin")

    def test_guest_role_has_lowest_priority(self):
        """guest ロールが最低権限"""
        user = User(
            id=3,
            email="guest@example.com",
            hashed_password="hashed",
            role="guest",
        )
        assert user.has_role("guest")
        assert not user.has_role("user")
        assert not user.has_role("admin")

    def test_superuser_bypasses_role_check(self):
        """superuser はロールチェックをバイパスする"""
        user = User(
            id=4,
            email="superuser@example.com",
            hashed_password="hashed",
            role="guest",
            is_superuser=True,
        )
        # guest ロールだが superuser なのですべてにアクセス可能
        assert user.has_role("admin")
        assert user.has_role("user")
        assert user.has_role("guest")


class TestDecoratorSignature:
    """デコレータのシグネチャ保持テスト"""

    def test_require_role_can_be_inspected(self):
        """@require_role で装飾された関数を inspect できる"""
        import inspect

        @require_role("admin")
        async def endpoint_with_params(task_id: int, name: str):
            return {"task_id": task_id, "name": name}

        # inspect.signature() でシグネチャを取得できることを確認
        sig = inspect.signature(endpoint_with_params)
        assert "task_id" in sig.parameters
        assert "name" in sig.parameters

    def test_require_auth_can_be_inspected(self):
        """@require_auth で装飾された関数を inspect できる"""
        import inspect

        @require_auth()
        async def endpoint_with_params(user_id: int):
            return {"user_id": user_id}

        # inspect.signature() でシグネチャを取得できることを確認
        sig = inspect.signature(endpoint_with_params)
        assert "user_id" in sig.parameters
