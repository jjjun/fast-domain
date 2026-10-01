"""Integration tests for update_endpoint with internal session mode.

This test module validates whether update_endpoint correctly persists
data to the database when using internal session mode (no session parameter).

Issue Context:
- fast-domain-internal-session-tracking.md reports that internal session
  mode fails to persist changes to the database
- state.modified becomes False after update_model_fields()
- External session mode (with session parameter) works correctly

Test Strategy:
- Uses the real database for internal session tests
- Uses db_test fixture for external session tests
- Validates that changes are actually persisted to database

Important Discovery:
- Internal session mode uses repom's public transaction helpers
- This creates a NEW session separate from db_test fixture
- Therefore, data created in db_test is not visible to internal session
- We need to commit data to the ACTUAL database for internal session tests
"""

from typing import Optional
from uuid import uuid4

import pytest
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from repom import AsyncBaseRepository
from repom.database import (
    _db_manager,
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


# Create test router
router = APIRouter()


class TestUpdateEndpointInternalSession:
    """Tests for update_endpoint with internal session mode."""

    def test_internal_session_persists_changes(self):
        """Test that internal session mode persists changes to database.

        This test verifies the issue reported in fast-domain-internal-session-tracking.md:
        - Create a user in the shared database (not db_test)
        - Update via endpoint WITHOUT session parameter (internal session)
        - Verify changes are persisted in database

        Note: We use the public transaction helper to write to the shared database.
        """
        user_id = None

        # Create the initial user in the shared database used by the internal session.
        with get_reusable_sync_transaction() as session:
            user = User(name="Original Name", email="original@example.com")
            session.add(user)
            session.flush()  # Flush to get ID
            user_id = user.id
            # Transaction will auto-commit on exit

        try:
            # Define endpoint WITHOUT session parameter (internal session mode)
            @update_endpoint(UserRepository, lookup_field="id")
            def update_user_internal(
                user_id: int,
                payload: UserUpdate,
            ):
                """Update user with internal session (no session param)"""
                pass

            # Execute update
            update_payload = UserUpdate(name="Updated Name", email="updated@example.com")
            result = update_user_internal(user_id=user_id, payload=update_payload)

            # Verify result contains updated data
            assert result["item"]["name"] == "Updated Name"
            assert result["item"]["email"] == "updated@example.com"

            # ⭐ Critical: Verify changes are ACTUALLY persisted in database
            with get_reusable_sync_session() as session:
                persisted_user = session.query(User).filter_by(id=user_id).first()

                # 🔍 THIS IS THE KEY TEST: Are changes actually in the database?
                assert persisted_user is not None, "User should exist in database"
                assert persisted_user.name == "Updated Name", f"Name should be persisted, but got: {persisted_user.name}"
                assert persisted_user.email == "updated@example.com", f"Email should be persisted, but got: {persisted_user.email}"
        finally:
            # Cleanup
            if user_id is not None:
                with get_reusable_sync_transaction() as session:
                    user = session.query(User).filter_by(id=user_id).first()
                    if user:
                        session.delete(user)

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

    def test_external_session_duplicate_unique_value_returns_400_and_preserves_row(self):
        suffix = uuid4().hex
        existing = AssetItemTagModel(name=f"existing-{suffix}")
        target = AssetItemTagModel(name=f"target-{suffix}")
        with get_reusable_sync_session() as session:
            session.add_all([existing, target])
            session.commit()
            target_id = target.id
            existing_id = existing.id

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
        with get_reusable_sync_session() as session:
            persisted_target = session.get(AssetItemTagModel, target_id)
            session.delete(persisted_target)
            session.delete(session.get(AssetItemTagModel, existing_id))
            session.commit()

    @pytest.mark.asyncio
    async def test_async_external_session_duplicate_unique_value_returns_400_and_preserves_row(
        self,
    ):
        async_engine = await _db_manager.get_async_engine()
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
        async with get_reusable_async_session() as session:
            persisted_target = await session.get(AssetItemTagModel, target_id)
            await session.delete(persisted_target)
            persisted_existing = await session.get(AssetItemTagModel, existing_id)
            await session.delete(persisted_existing)
            await session.commit()

    def test_internal_session_with_result_param(self):
        """Test internal session with Optional Result Pattern.

        This tests whether using _updated_result parameter affects persistence.
        """
        # Create initial user
        with get_reusable_sync_transaction() as session:
            user = User(name="Original", email="original@example.com")
            session.add(user)
            session.flush()  # Flush to get ID before commit
            user_id = user.id
            # Transaction will auto-commit on exit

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

        # Cleanup
        with get_reusable_sync_transaction() as session:
            user = session.query(User).filter_by(id=user_id).first()
            session.delete(user)
            session.commit()

    def test_internal_session_multiple_fields_update(self):
        """Test updating multiple fields with internal session."""
        # Create initial user
        with get_reusable_sync_transaction() as session:
            user = User(name="Multi Field", email="multi@example.com")
            session.add(user)
            session.flush()  # Flush to get ID before commit
            user_id = user.id
            # Transaction will auto-commit on exit

        @update_endpoint(UserRepository, lookup_field="id")
        def update_user_multi(
            user_id: int,
            payload: UserUpdate,
        ):
            pass

        # Update both fields
        update_payload = UserUpdate(name="All New Name", email="allnew@example.com")
        update_user_multi(user_id=user_id, payload=update_payload)

        # Verify persistence of all fields
        with get_reusable_sync_session() as session:
            persisted_user = session.query(User).filter_by(id=user_id).first()

            assert persisted_user.name == "All New Name"
            assert persisted_user.email == "allnew@example.com"

        # Cleanup
        with get_reusable_sync_transaction() as session:
            user = session.query(User).filter_by(id=user_id).first()
            session.delete(user)
            session.commit()

    def test_internal_session_partial_update(self):
        """Test partial update (only one field) with internal session."""
        # Create initial user
        with get_reusable_sync_transaction() as session:
            user = User(name="Partial Test", email="partial@example.com")
            session.add(user)
            session.flush()  # Flush to get ID before commit
            user_id = user.id
            original_email = user.email
            # Transaction will auto-commit on exit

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

        # Cleanup
        with get_reusable_sync_transaction() as session:
            user = session.query(User).filter_by(id=user_id).first()
            session.delete(user)
            session.commit()
