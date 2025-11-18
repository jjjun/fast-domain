"""Integration tests for CRUD operations with real database.

This test module validates actual database operations using repom's
Transaction Rollback pattern for test isolation.

Test Strategy:
- Uses real SQLAlchemy models (User, Product) from test fixtures
- Validates actual INSERT, UPDATE, DELETE operations
- Tests Transaction Rollback isolation between tests
- Uses factory-boy for flexible test data generation
"""

import pytest
from tests.fixtures.test_models.user import User
from tests.fixtures.test_models.product import Product
from tests.factories import UserFactory, ProductFactory


class TestUserCRUD:
    """Tests for User model CRUD operations with real database."""

    def test_create_user(self, db_test):
        """Test creating a user in the database."""
        # Create a user
        user = User(name="Test User", email="test@example.com")
        db_test.add(user)
        db_test.commit()

        # Verify it was saved with ID
        assert user.id is not None
        assert user.name == "Test User"
        assert user.email == "test@example.com"

    def test_read_user(self, db_test):
        """Test reading a user from the database."""
        # Create and save a user
        user = User(name="Read Test", email="read@example.com")
        db_test.add(user)
        db_test.commit()
        user_id = user.id

        # Read it back
        found = db_test.query(User).filter_by(id=user_id).first()
        assert found is not None
        assert found.name == "Read Test"
        assert found.email == "read@example.com"

    def test_update_user(self, db_test):
        """Test updating a user in the database."""
        # Create a user
        user = User(name="Original Name", email="original@example.com")
        db_test.add(user)
        db_test.commit()
        user_id = user.id

        # Update it
        user.name = "Updated Name"
        user.email = "updated@example.com"
        db_test.commit()

        # Verify the update
        updated = db_test.query(User).filter_by(id=user_id).first()
        assert updated.name == "Updated Name"
        assert updated.email == "updated@example.com"

    def test_delete_user(self, db_test):
        """Test deleting a user from the database."""
        # Create a user
        user = User(name="Delete Me", email="delete@example.com")
        db_test.add(user)
        db_test.commit()
        user_id = user.id

        # Delete it
        db_test.delete(user)
        db_test.commit()

        # Verify it's gone
        deleted = db_test.query(User).filter_by(id=user_id).first()
        assert deleted is None


class TestProductCRUD:
    """Tests for Product model CRUD operations with real database."""

    def test_create_product(self, db_test):
        """Test creating a product in the database."""
        # Create a product
        product = Product(name="Test Product", price=99.99)
        db_test.add(product)
        db_test.commit()

        # Verify it was saved with ID
        assert product.id is not None
        assert product.name == "Test Product"
        assert product.price == 99.99

    def test_read_product(self, db_test):
        """Test reading a product from the database."""
        # Create and save a product
        product = Product(name="Read Product", price=49.99)
        db_test.add(product)
        db_test.commit()
        product_id = product.id

        # Read it back
        found = db_test.query(Product).filter_by(id=product_id).first()
        assert found is not None
        assert found.name == "Read Product"
        assert found.price == 49.99

    def test_update_product(self, db_test):
        """Test updating a product in the database."""
        # Create a product
        product = Product(name="Original Product", price=100.00)
        db_test.add(product)
        db_test.commit()
        product_id = product.id

        # Update it
        product.name = "Updated Product"
        product.price = 150.00
        db_test.commit()

        # Verify the update
        updated = db_test.query(Product).filter_by(id=product_id).first()
        assert updated.name == "Updated Product"
        assert updated.price == 150.00

    def test_delete_product(self, db_test):
        """Test deleting a product from the database."""
        # Create a product
        product = Product(name="Delete Product", price=25.00)
        db_test.add(product)
        db_test.commit()
        product_id = product.id

        # Delete it
        db_test.delete(product)
        db_test.commit()

        # Verify it's gone
        deleted = db_test.query(Product).filter_by(id=product_id).first()
        assert deleted is None


class TestTransactionIsolation:
    """Tests for Transaction Rollback isolation between tests."""

    def test_database_starts_empty(self, db_test):
        """Verify database is empty at start of test (rollback worked)."""
        user_count = db_test.query(User).count()
        product_count = db_test.query(Product).count()

        assert user_count == 0, "User table should be empty due to rollback"
        assert product_count == 0, "Product table should be empty due to rollback"

    def test_data_persists_within_test(self, db_test):
        """Verify data persists within the same test."""
        # Add some data
        user = User(name="Test User", email="test@example.com")
        product = Product(name="Test Product", price=50.00)
        db_test.add_all([user, product])
        db_test.commit()

        # Verify it exists in the same test
        assert db_test.query(User).count() == 1
        assert db_test.query(Product).count() == 1

    def test_previous_test_data_was_rolled_back(self, db_test):
        """Verify data from previous test was rolled back."""
        # This should be empty because previous test's data was rolled back
        user_count = db_test.query(User).count()
        product_count = db_test.query(Product).count()

        assert user_count == 0, "Previous test data should be rolled back"
        assert product_count == 0, "Previous test data should be rolled back"


class TestFactoryIntegration:
    """Tests for factory-boy integration with database operations."""

    def test_create_user_from_factory(self, db_test):
        """Test creating a user using factory-generated data."""
        # Generate user data with factory
        user_data = UserFactory.build()

        # Create user from factory data
        user = User(name=user_data['name'], email=user_data['email'])
        db_test.add(user)
        db_test.commit()

        # Verify it was saved
        assert user.id is not None
        assert user.name == user_data['name']
        assert user.email == user_data['email']

    def test_bulk_create_users_from_factory(self, db_test):
        """Test creating multiple users using factory."""
        # Generate multiple user data
        user_data_list = UserFactory.build_batch(5)

        # Create users from factory data
        users = [User(name=data['name'], email=data['email']) for data in user_data_list]
        db_test.add_all(users)
        db_test.commit()

        # Verify all were saved
        count = db_test.query(User).count()
        assert count == 5

    def test_factory_generates_unique_data(self, db_test):
        """Test that factory generates unique data for each call."""
        # Generate two users
        user1_data = UserFactory.build()
        user2_data = UserFactory.build()

        # Verify they have different data
        assert user1_data['name'] != user2_data['name']
        assert user1_data['email'] != user2_data['email']

    def test_factory_custom_data(self, db_test):
        """Test that factory accepts custom data."""
        # Generate user with custom data
        custom_name = "Custom Name"
        custom_email = "custom@example.com"
        user_data = UserFactory.build(name=custom_name, email=custom_email)

        # Verify custom data was used
        assert user_data['name'] == custom_name
        assert user_data['email'] == custom_email


class TestComplexScenarios:
    """Tests for complex database scenarios."""

    def test_multiple_operations_in_one_test(self, db_test):
        """Test multiple CRUD operations in a single test."""
        # Create
        user = User(name="Multi Op User", email="multi@example.com")
        db_test.add(user)
        db_test.commit()
        user_id = user.id

        # Read
        found = db_test.query(User).filter_by(id=user_id).first()
        assert found is not None

        # Update
        found.name = "Updated Multi"
        db_test.commit()

        # Verify update
        updated = db_test.query(User).filter_by(id=user_id).first()
        assert updated.name == "Updated Multi"

        # Delete
        db_test.delete(updated)
        db_test.commit()

        # Verify deletion
        deleted = db_test.query(User).filter_by(id=user_id).first()
        assert deleted is None

    def test_query_with_filters(self, db_test):
        """Test querying with various filters."""
        # Create multiple users
        users = [
            User(name="Alice", email="alice@example.com"),
            User(name="Bob", email="bob@example.com"),
            User(name="Charlie", email="charlie@example.com"),
        ]
        db_test.add_all(users)
        db_test.commit()

        # Query by name
        alice = db_test.query(User).filter_by(name="Alice").first()
        assert alice is not None
        assert alice.email == "alice@example.com"

        # Query by email
        bob = db_test.query(User).filter_by(email="bob@example.com").first()
        assert bob is not None
        assert bob.name == "Bob"

        # Count all users
        count = db_test.query(User).count()
        assert count == 3
