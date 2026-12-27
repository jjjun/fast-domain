"""Test data factories.

``UserFactory.with_password`` builds an auth ``User`` model for tests. Faker
generates the e-mail address and the display name that the caller does not
pass.
"""

from faker import Faker

fake = Faker()


class UserFactory:
    """Factory for the auth User model.

    Usage:
        user = UserFactory.with_password("password123")
        user = UserFactory.with_password("password123", email="test@example.com")
    """

    @classmethod
    def with_password(cls, password: str, **kwargs):
        """Build an auth User model with hashed password.

        Args:
            password: Plain password to be hashed
            **kwargs: Additional User attributes (email, role, etc.)

        Returns:
            User model instance (not saved to DB)

        Example:
            user = UserFactory.with_password("testpass123", email="test@test.com")
            user = UserFactory.with_password("admin123", role="admin", is_superuser=False)
        """
        from fast_domain.auth.manager import get_password_helper
        from fast_domain.auth.models import User

        password_helper = get_password_helper()

        # デフォルト値
        defaults = {
            'email': kwargs.get('email', fake.email()),
            'role': kwargs.get('role', 'user'),
            'tenant': kwargs.get('tenant', 'default'),
            'display_name': kwargs.get('display_name', fake.name()),
            'avatar_url': kwargs.get('avatar_url', None),
            'bio': kwargs.get('bio', None),
            'is_active': kwargs.get('is_active', True),
            'is_verified': kwargs.get('is_verified', True),
            'is_superuser': kwargs.get('is_superuser', False),
        }

        # kwargs でオーバーライド
        defaults.update(kwargs)
        # hashed_password は password から作るので削除
        if 'hashed_password' in kwargs:
            del defaults['hashed_password']
        defaults['hashed_password'] = password_helper.hash(password)

        return User(**defaults)


__all__ = [
    'UserFactory',
]
