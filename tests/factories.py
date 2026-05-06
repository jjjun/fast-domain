"""Test data factories using factory-boy.

These factories generate test data for models used in tests.
Using factory-boy provides:
- Automatic generation of realistic test data
- Easy creation of multiple instances with varied data
- Flexible customization of test data
"""

import factory
from faker import Faker

fake = Faker()


# --- Base Factory Configuration ---


class BaseFactory(factory.Factory):
    """Base factory with common configuration."""

    class Meta:
        abstract = True


# --- Test Model Factories ---


class TaskFactory(BaseFactory):
    """Factory for Task model used in decorator tests.

    Usage:
        # Create a single task
        task = TaskFactory.build()

        # Create with custom values
        task = TaskFactory.build(title="Custom Title")

        # Create multiple tasks
        tasks = TaskFactory.build_batch(10)
    """

    class Meta:
        model = dict  # Task model is defined in tests, use dict for flexibility

    id = factory.Sequence(lambda n: n + 1)
    title = factory.Faker('sentence', nb_words=4)
    description = factory.Faker('text', max_nb_chars=200)
    status = factory.Iterator(['pending', 'in_progress', 'completed'])
    tags = factory.LazyFunction(lambda: fake.words(nb=3))

    @classmethod
    def build(cls, **kwargs):
        """Build a task dict with generated data."""
        return {
            'id': kwargs.get('id', cls._meta.get_model_class().__dict__.get('id', factory.Sequence(lambda n: n + 1))),
            'title': kwargs.get('title', fake.sentence(nb_words=4)),
            'description': kwargs.get('description', fake.text(max_nb_chars=200)),
            'status': kwargs.get('status', fake.random_element(['pending', 'in_progress', 'completed'])),
            'tags': kwargs.get('tags', fake.words(nb=3)),
        }

    @classmethod
    def build_batch(cls, size, **kwargs):
        """Build multiple task dicts."""
        return [cls.build(**kwargs) for _ in range(size)]


class UserFactory(BaseFactory):
    """Factory for User model (supports both dict and auth User model).

    Usage:
        # Dictionary version (for legacy tests)
        user_dict = UserFactory.build()

        # Auth User model version (with password hashing)
        user = UserFactory.with_password("password123")
        user = UserFactory.with_password("password123", email="test@example.com")

        # Multiple users
        users = UserFactory.build_batch_with_password(5, "password123")
    """

    class Meta:
        model = dict

    @classmethod
    def build(cls, **kwargs):
        """Build a user dict with generated data (legacy method)."""
        # Simple counter for ID generation
        if not hasattr(cls, '_id_counter'):
            cls._id_counter = 0
        cls._id_counter += 1

        return {
            'id': kwargs.get('id', cls._id_counter),
            'name': kwargs.get('name', fake.name()),
            'email': kwargs.get('email', fake.email()),
        }

    @classmethod
    def build_batch(cls, size, **kwargs):
        """Build multiple user dicts (legacy method)."""
        return [cls.build(**kwargs) for _ in range(size)]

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
        from fast_domain.auth.manager import build_password_helper_for_scheme
        from fast_domain.auth.models import User
        from fast_domain.config import config

        # Use the same password hashing scheme as the app
        password_helper = build_password_helper_for_scheme(config.auth.password_hash_scheme)

        # デフォルト値
        defaults = {
            'email': kwargs.get('email', fake.email()),
            'hashed_password': password_helper.hash(password),
            'role': kwargs.get('role', 'user'),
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

    @classmethod
    def build_batch_with_password(cls, size: int, password: str, **kwargs):
        """Build multiple auth User models with the same password.

        Args:
            size: Number of users to create
            password: Plain password for all users
            **kwargs: Common attributes for all users

        Returns:
            List of User model instances

        Example:
            users = UserFactory.build_batch_with_password(5, "testpass123")
        """
        return [cls.with_password(password, **kwargs) for _ in range(size)]


class ProductFactory(BaseFactory):
    """Factory for Product model.

    Usage:
        product = ProductFactory.build()
        product_dict = ProductFactory.build(price=99.99)
    """

    class Meta:
        model = dict

    @classmethod
    def build(cls, **kwargs):
        """Build a product dict with generated data."""
        # Simple counter for ID generation
        if not hasattr(cls, '_id_counter'):
            cls._id_counter = 0
        cls._id_counter += 1

        return {
            'id': kwargs.get('id', cls._id_counter),
            'name': kwargs.get('name', fake.word()),
            'price': kwargs.get('price', round(fake.pyfloat(left_digits=3, right_digits=2, positive=True, min_value=1, max_value=999), 2)),
        }

    @classmethod
    def build_batch(cls, size, **kwargs):
        """Build multiple product dicts."""
        return [cls.build(**kwargs) for _ in range(size)]


__all__ = [
    'TaskFactory',
    'UserFactory',
    'ProductFactory',
]
