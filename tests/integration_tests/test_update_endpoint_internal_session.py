"""Integration tests for update_endpoint with internal session mode.

This test module validates whether update_endpoint correctly persists
data to the database when using internal session mode (no session parameter).

Test Strategy:
- The internal session tests do not request db_test. They create their rows
  with repom's public transaction helper, which commits them to the test
  database, and the create_shared_user fixture deletes the rows afterwards
- The external session tests pass a session to the endpoint: db_test, or a
  session from repom's public session helpers with a cleanup fixture
- Validates that changes are actually persisted to database

Sessions:
- Internal session mode uses repom's public transaction helpers, which take
  their session from repom's global manager
- tests/conftest.py binds the manager's sync engine to the test database in
  every test, so a test that does not request db_test commits its rows there
  and has to delete them itself
- tests/conftest.py builds db_test with bind_global_manager=True. In a test
  that requests db_test, the manager's sessions join the fixture transaction:
  the endpoint reads the rows written through db_test, and its writes are
  rolled back when the test ends
- See "Session-less decorator endpoints" in docs/guides/testing/README.md
"""

from typing import Optional
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel
from repom import AsyncBaseRepository
from repom.database import (
    get_db_manager,
    get_reusable_async_session,
    get_reusable_sync_session,
    get_reusable_sync_transaction,
)
from repom.repositories.base_repository import BaseRepository

from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.endpoints.update import update_endpoint
from tests.fixtures.test_models.user import User


# Pydantic schema for update
class UserUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None


# Repository
class UserRepository(BaseRepository[User]):
    pass


class AssetItemTagUpdate(BaseModel):
    name: Optional[str] = None


class SyncAssetItemTagRepository(BaseRepository[AssetItemTagModel]):
    pass


class AsyncAssetItemTagRepository(AsyncBaseRepository[AssetItemTagModel]):
    pass


@pytest.fixture
def create_shared_user():
    user_ids = []

    def create_user(**values):
        with get_reusable_sync_transaction() as session:
            user = User(**values)
            session.add(user)
            session.flush()
            user_id = user.id
            user_ids.append(user_id)
        return user_id

    yield create_user

    if user_ids:
        with get_reusable_sync_transaction() as session:
            users = session.query(User).filter(User.id.in_(user_ids)).all()
            for user in users:
                session.delete(user)


@pytest.fixture
def cleanup_sync_asset_tags():
    tag_ids = []
    yield tag_ids.extend

    if tag_ids:
        with get_reusable_sync_transaction() as session:
            tags = session.query(AssetItemTagModel).filter(
                AssetItemTagModel.id.in_(tag_ids)
            ).all()
            for tag in tags:
                session.delete(tag)


@pytest_asyncio.fixture
async def cleanup_async_asset_tags():
    tag_ids = []
    yield tag_ids.extend

    if tag_ids:
        async with get_reusable_async_session() as session:
            for tag_id in tag_ids:
                tag = await session.get(AssetItemTagModel, tag_id)
                if tag is not None:
                    await session.delete(tag)
            await session.commit()


class TestUpdateEndpointInternalSession:
    """Tests for update_endpoint with internal session mode."""

    def test_model_allowlist_persists_allowed_patch_and_rejects_other_fields(
        self, create_shared_user, monkeypatch
    ):
        monkeypatch.setattr(User, "updatable_fields", {"name"}, raising=False)
        user_id = create_shared_user(
            name="Original Name",
            email="original@example.com",
        )

        router = APIRouter()

        @router.patch("/users/{user_id}")
        @update_endpoint(UserRepository, lookup_field="id")
        def update_user(user_id: int, payload: UserUpdate):
            pass

        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)

        response = client.patch(
            f"/users/{user_id}",
            json={"name": "Allowed Name"},
        )

        assert response.status_code == 200

        with get_reusable_sync_session() as session:
            persisted_user = session.query(User).filter_by(id=user_id).first()
            assert persisted_user.name == "Allowed Name"
            assert persisted_user.email == "original@example.com"

        response = client.patch(
            f"/users/{user_id}",
            json={"email": "blocked@example.com"},
        )

        assert response.status_code == 422
        assert response.json()["detail"] == "Fields are not allowed to be updated: email"

        with get_reusable_sync_session() as session:
            persisted_user = session.query(User).filter_by(id=user_id).first()
            assert persisted_user.name == "Allowed Name"
            assert persisted_user.email == "original@example.com"

    def test_internal_session_persists_changes(self, create_shared_user):
        """Test that internal session mode persists changes to database.

        - Create a user in the test database, outside a db_test transaction
        - Update via endpoint WITHOUT session parameter (internal session)
        - Verify changes are persisted in database

        Note: We use the public transaction helper, which commits the user.
        """
        user_id = create_shared_user(
            name="Original Name",
            email="original@example.com",
        )

        @update_endpoint(UserRepository, lookup_field="id")
        def update_user_internal(
            user_id: int,
            payload: UserUpdate,
        ):
            """Update user with internal session (no session param)"""
            pass

        update_payload = UserUpdate(name="Updated Name", email="updated@example.com")
        result = update_user_internal(user_id=user_id, payload=update_payload)

        assert result["item"]["name"] == "Updated Name"
        assert result["item"]["email"] == "updated@example.com"

        with get_reusable_sync_session() as session:
            persisted_user = session.query(User).filter_by(id=user_id).first()

            assert persisted_user is not None, "User should exist in database"
            assert persisted_user.name == "Updated Name", f"Name should be persisted, but got: {persisted_user.name}"
            assert persisted_user.email == "updated@example.com", f"Email should be persisted, but got: {persisted_user.email}"

    def test_external_session_persists_changes(self, db_test):
        """Test that external session mode persists changes to database.

        This test serves as a control - external session mode is known to work.
        """
        # Create initial user
        user = User(name="Original Name", email="original@example.com")
        db_test.add(user)
        db_test.commit()
        user_id = user.id

        # Clear session
        db_test.expire_all()

        # Define endpoint WITH session parameter (external session mode)
        @update_endpoint(UserRepository, lookup_field="id")
        def update_user_external(
            user_id: int,
            payload: UserUpdate,
            session=None,  # ← External session parameter
        ):
            """Update user with external session"""
            pass

        # Execute update with session
        update_payload = UserUpdate(name="Updated Name External", email="updated.ext@example.com")
        result = update_user_external(user_id=user_id, payload=update_payload, session=db_test)

        # Verify result
        assert result["item"]["name"] == "Updated Name External"
        assert result["item"]["email"] == "updated.ext@example.com"

        # Verify persistence
        db_test.expire_all()
        persisted_user = db_test.query(User).filter_by(id=user_id).first()

        assert persisted_user is not None
        assert persisted_user.name == "Updated Name External"
        assert persisted_user.email == "updated.ext@example.com"

    def test_external_session_duplicate_unique_value_returns_400_and_preserves_row(
        self, cleanup_sync_asset_tags
    ):
        suffix = uuid4().hex
        existing = AssetItemTagModel(name=f"existing-{suffix}")
        target = AssetItemTagModel(name=f"target-{suffix}")
        with get_reusable_sync_session() as session:
            session.add_all([existing, target])
            session.commit()
            target_id = target.id
            existing_id = existing.id
        cleanup_sync_asset_tags((target_id, existing_id))

        @update_endpoint(
            SyncAssetItemTagRepository,
            lookup_field="id",
            unique_fields=["name"],
        )
        def update_tag(tag_id: int, payload: AssetItemTagUpdate, session=None):
            pass

        with get_reusable_sync_session() as session:
            with pytest.raises(HTTPException) as exc_info:
                update_tag(
                    tag_id=target_id,
                    payload=AssetItemTagUpdate(name=f"existing-{suffix}"),
                    session=session,
                )
            persisted_target = session.get(AssetItemTagModel, target_id)
            assert persisted_target.name == f"target-{suffix}"

        assert exc_info.value.status_code == 400
        assert exc_info.value.detail == "AssetItemTagModel with this name already exists"

    async def test_async_external_session_duplicate_unique_value_returns_400_and_preserves_row(
        self, cleanup_async_asset_tags
    ):
        async_engine = await get_db_manager().get_async_engine()
        async with async_engine.begin() as connection:
            await connection.run_sync(AssetItemTagModel.__table__.create, checkfirst=True)

        suffix = uuid4().hex
        existing = AssetItemTagModel(name=f"async-existing-{suffix}")
        target = AssetItemTagModel(name=f"async-target-{suffix}")
        async with get_reusable_async_session() as session:
            session.add_all([existing, target])
            await session.commit()
            target_id = target.id
            existing_id = existing.id
        cleanup_async_asset_tags((target_id, existing_id))

        @update_endpoint(
            AsyncAssetItemTagRepository,
            lookup_field="id",
            unique_fields=["name"],
        )
        async def update_tag(tag_id: int, payload: AssetItemTagUpdate, session=None):
            pass

        async with get_reusable_async_session() as session:
            with pytest.raises(HTTPException) as exc_info:
                await update_tag(
                    tag_id=target_id,
                    payload=AssetItemTagUpdate(name=f"async-existing-{suffix}"),
                    session=session,
                )
            persisted_target = await session.get(AssetItemTagModel, target_id)
            assert persisted_target.name == f"async-target-{suffix}"

        assert exc_info.value.status_code == 400
        assert exc_info.value.detail == "AssetItemTagModel with this name already exists"
    def test_internal_session_with_result_param(self, create_shared_user):
        """Test internal session with Optional Result Pattern.

        This tests whether using _updated_result parameter affects persistence.
        """
        user_id = create_shared_user(name="Original", email="original@example.com")

        # Define endpoint with _updated_result
        @update_endpoint(UserRepository, lookup_field="id")
        def update_user_with_result(
            user_id: int,
            payload: UserUpdate,
            _updated_result: dict = None,
        ):
            """Update with Optional Result Pattern"""
            # Add custom field
            _updated_result["item"]["updated_by"] = "test_user"
            return _updated_result

        # Execute update
        update_payload = UserUpdate(name="Updated With Result", email="result@example.com")
        result = update_user_with_result(user_id=user_id, payload=update_payload)

        # Verify custom field was added
        assert result["item"]["updated_by"] == "test_user"

        # 🔍 Verify persistence (this might fail if Optional Result Pattern breaks persistence)
        with get_reusable_sync_session() as session:
            persisted_user = session.query(User).filter_by(id=user_id).first()

            assert persisted_user is not None
            assert persisted_user.name == "Updated With Result"
            assert persisted_user.email == "result@example.com"

    def test_internal_session_partial_update(self, create_shared_user):
        """Test partial update (only one field) with internal session."""
        original_email = "partial@example.com"
        user_id = create_shared_user(name="Partial Test", email=original_email)

        @update_endpoint(UserRepository, lookup_field="id")
        def update_user_partial(
            user_id: int,
            payload: UserUpdate,
        ):
            pass

        # Update only name
        update_payload = UserUpdate(name="Only Name Changed")
        update_user_partial(user_id=user_id, payload=update_payload)

        # Verify persistence
        with get_reusable_sync_session() as session:
            persisted_user = session.query(User).filter_by(id=user_id).first()

            assert persisted_user.name == "Only Name Changed"
            assert persisted_user.email == original_email  # Should remain unchanged
