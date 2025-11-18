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
    """Factory for User model.

    Usage:
        user = UserFactory.build()
        user_dict = UserFactory.build(name="John Doe")
    """

    class Meta:
        model = dict

    @classmethod
    def build(cls, **kwargs):
        """Build a user dict with generated data."""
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
        """Build multiple user dicts."""
        return [cls.build(**kwargs) for _ in range(size)]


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
