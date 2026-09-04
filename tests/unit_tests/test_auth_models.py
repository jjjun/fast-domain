"""Unit tests for authentication models."""

from fast_domain.auth.manager import requires_admin_password_guard
from fast_domain.auth.models import User, UserRole


class TestUserRole:
    def test_role_values(self):
        assert UserRole.ADMIN.value == "admin"
        assert UserRole.USER.value == "user"

    def test_role_is_string_enum(self):
        assert UserRole.ADMIN == "admin"
        assert UserRole.USER == "user"


class TestUserModel:
    def test_user_repr(self):
        user = User(
            id=1,
            tenant="default",
            email="test@example.com",
            hashed_password="hashed",
            role="user",
            display_name="Test User",
        )
        assert (
            repr(user)
            == "<User(id=1, tenant='default', email='test@example.com', "
            "role='user', display_name='Test User')>"
        )

    def test_has_role_with_matching_role(self):
        user = User(
            id=1,
            email="test@example.com",
            hashed_password="hashed",
            role="user",
            tenant="default",
            display_name="Test User",
        )
        assert user.has_role("user") is True
        assert user.has_role(UserRole.USER) is True

    def test_has_role_with_higher_role(self):
        admin = User(
            id=1,
            email="admin@example.com",
            hashed_password="hashed",
            role="admin",
            tenant="default",
            display_name="Admin",
        )
        assert admin.has_role("user") is True

    def test_has_role_with_lower_role(self):
        user = User(
            id=1,
            email="user@example.com",
            hashed_password="hashed",
            role="user",
            tenant="default",
            display_name="User",
        )
        assert user.has_role("admin") is False

    def test_has_role_superuser_does_not_bypass_role_hierarchy(self):
        superuser = User(
            id=1,
            email="super@example.com",
            hashed_password="hashed",
            role="user",
            tenant="default",
            display_name="Super User",
            is_superuser=True,
        )
        assert superuser.has_role("admin") is False
        assert superuser.has_role("user") is True

    def test_has_role_role_hierarchy(self):
        admin = User(id=1, email="admin@example.com", hashed_password="hashed", role="admin", tenant="default", display_name="Admin")
        user = User(id=2, email="user@example.com", hashed_password="hashed", role="user", tenant="default", display_name="User")

        assert admin.has_role("admin") is True
        assert admin.has_role("user") is True

        assert user.has_role("admin") is False
        assert user.has_role("user") is True

    def test_has_role_with_unknown_role(self):
        user = User(
            id=1,
            email="test@example.com",
            hashed_password="hashed",
            role="user",
            tenant="default",
            display_name="Test User",
        )
        assert user.has_role("unknown") is False

    def test_arbitrary_role_fails_all_threshold_gates(self):
        user = User(
            id=1,
            email="visitor@example.com",
            hashed_password="hashed",
            role="visitor",
            tenant="default",
            display_name="Visitor",
        )
        assert user.has_role(UserRole.USER) is False
        assert user.has_role(UserRole.ADMIN) is False
        assert user.has_role("visitor") is False


class TestAdminPasswordGuardRoles:
    def test_default_admin_role_requires_guard(self):
        assert requires_admin_password_guard("super-admin", "super-admin") is True

    def test_builtin_admin_role_requires_guard_even_with_custom_default_admin_role(self):
        assert requires_admin_password_guard("admin", "super-admin") is True

    def test_regular_user_role_does_not_require_guard(self):
        assert requires_admin_password_guard("user", "super-admin") is False
