"""Unit tests for authentication models.

UserモデルとUserRoleの基本機能をテスト。
"""

import pytest

from fast_domain.auth.models import User, UserRole


class TestUserRole:
    """UserRole enumのテスト"""

    def test_role_values(self):
        """ロール値が正しく定義されているか"""
        assert UserRole.ADMIN.value == "admin"
        assert UserRole.USER.value == "user"
        assert UserRole.GUEST.value == "guest"

    def test_role_is_string_enum(self):
        """ロールがstrとして扱えるか"""
        assert UserRole.ADMIN.value == "admin"
        assert UserRole.USER.value == "user"
        # Enumを文字列として使える
        assert UserRole.ADMIN == "admin"  # __eq__ で比較可能


class TestUserModel:
    """UserモデルのTestUserModel"""

    def test_user_repr(self):
        """User.__repr__()が正しく動作するか"""
        user = User(id=1, email="test@example.com", hashed_password="hashed", role="user")
        assert repr(user) == "<User(id=1, email='test@example.com', role='user')>"

    def test_has_role_with_matching_role(self):
        """同じロールを持つ場合"""
        user = User(id=1, email="test@example.com", hashed_password="hashed", role="user")
        assert user.has_role("user") is True
        assert user.has_role(UserRole.USER) is True

    def test_has_role_with_higher_role(self):
        """より高いロールを持つ場合"""
        admin = User(id=1, email="admin@example.com", hashed_password="hashed", role="admin")
        assert admin.has_role("user") is True  # admin > user
        assert admin.has_role("guest") is True  # admin > guest

    def test_has_role_with_lower_role(self):
        """より低いロールしか持たない場合"""
        guest = User(id=1, email="guest@example.com", hashed_password="hashed", role="guest")
        assert guest.has_role("user") is False  # guest < user
        assert guest.has_role("admin") is False  # guest < admin

    def test_has_role_superuser_has_all_roles(self):
        """スーパーユーザは全ロールを持つ"""
        superuser = User(
            id=1,
            email="super@example.com",
            hashed_password="hashed",
            role="user",
            is_superuser=True,
        )
        assert superuser.has_role("admin") is True
        assert superuser.has_role("user") is True
        assert superuser.has_role("guest") is True

    def test_has_role_role_hierarchy(self):
        """ロール階層が正しく機能するか"""
        admin = User(id=1, email="admin@example.com", hashed_password="hashed", role="admin")
        user = User(id=2, email="user@example.com", hashed_password="hashed", role="user")
        guest = User(id=3, email="guest@example.com", hashed_password="hashed", role="guest")

        # admin は全ロールを持つ
        assert admin.has_role("admin") is True
        assert admin.has_role("user") is True
        assert admin.has_role("guest") is True

        # user は user と guest を持つ
        assert user.has_role("admin") is False
        assert user.has_role("user") is True
        assert user.has_role("guest") is True

        # guest は guest のみ
        assert guest.has_role("admin") is False
        assert guest.has_role("user") is False
        assert guest.has_role("guest") is True

    def test_has_role_with_unknown_role(self):
        """未知のロールの場合"""
        user = User(id=1, email="test@example.com", hashed_password="hashed", role="user")
        assert user.has_role("unknown") is False  # 未知のロールは拒否
