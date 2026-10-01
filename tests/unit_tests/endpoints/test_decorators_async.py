"""Tests for CRUD endpoint decorators (async version).

This test module validates async decorator functionality:
- Async function detection via inspect.iscoroutinefunction()
- Async repository operations (await calls)
- Async session handling
- Optional Result Pattern with async functions

Test Strategy:
- Mirrors test_decorators.py structure but for async functions
- Uses AsyncMock for async repository methods
- Validates that async versions call async_find_and_serialize
- Verifies await is used for repository operations
"""

import inspect
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError

from fast_domain.endpoints import (
    create_endpoint,
    delete_endpoint,
    list_endpoint,
    read_endpoint,
    update_endpoint,
)

# --- Test Models and Schemas ---


class TaskCreate(BaseModel):
    """Create schema for Task"""
    title: str
    description: str = ""


class TaskUpdate(BaseModel):
    """Update schema for Task"""
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None


class TaskFilterParams(BaseModel):
    """Filter parameters for Task"""
    status: str | None = None


# --- Test Fixtures ---


@pytest.fixture
def mock_async_repository():
    """Mock async repository for testing"""
    repo = Mock()
    repo.model = Mock()
    repo.model.__name__ = "Task"

    # Async methods
    repo.get_by = AsyncMock()
    repo.dict_save = AsyncMock()
    repo.save = AsyncMock()
    repo.remove = AsyncMock()

    return repo


@pytest.fixture
def mock_model():
    """Mock model instance"""
    model = Mock()
    model.id = 1
    model.title = "Test Task"
    model.description = "Test Description"
    model.to_dict = Mock(return_value={
        "id": 1,
        "title": "Test Task",
        "description": "Test Description"
    })
    return model


# --- list_endpoint Tests (Async) ---


class TestListEndpointAsync:
    """Tests for list_endpoint decorator (async version)"""

    @pytest.mark.asyncio
    async def test_async_basic_list_without_result_param(self, mock_async_repository):
        """Test async list endpoint without optional result parameter"""
        mock_repo_class = Mock(return_value=mock_async_repository)

        @list_endpoint(mock_repo_class)
        async def endpoint(pagination: dict, order_params: dict, filter_params: TaskFilterParams):
            pass

        # Mock async_find_and_serialize
        with patch('fast_domain.endpoints.list.async_find_and_serialize') as mock_find:
            mock_find.return_value = {
                "items": [{"id": 1, "title": "Task 1"}],
                "total": 1
            }

            result = await endpoint(
                pagination={"limit": 10, "offset": 0},
                order_params={"order_by": "created_at:desc"},
                filter_params=TaskFilterParams()
            )

            assert result["items"] == [{"id": 1, "title": "Task 1"}]
            assert result["total"] == 1

            # Verify async_find_and_serialize was called
            mock_find.assert_called_once()

    @pytest.mark.asyncio
    async def test_async_list_with_optional_result_param(self, mock_async_repository):
        """Test async list endpoint with optional result parameter"""
        mock_repo_class = Mock(return_value=mock_async_repository)

        @list_endpoint(mock_repo_class)
        async def endpoint(
            pagination: dict,
            order_params: dict,
            filter_params: TaskFilterParams,
            _list_result: dict = None
        ):
            # Custom processing
            _list_result["custom_field"] = "custom_value"
            return _list_result

        with patch('fast_domain.endpoints.list.async_find_and_serialize') as mock_find:
            mock_find.return_value = {
                "items": [{"id": 1}],
                "total": 1
            }

            result = await endpoint(
                pagination={},
                order_params={},
                filter_params=TaskFilterParams()
            )

            assert result["custom_field"] == "custom_value"
            assert result["items"] == [{"id": 1}]

    @pytest.mark.asyncio
    async def test_async_list_with_default_order_by(self, mock_async_repository):
        """Test async list endpoint with default_order_by parameter

        Note: default_order_by is now passed as a string directly to repom.
        repom will handle parsing internally via set_find_option().
        """
        mock_repo_class = Mock(return_value=mock_async_repository)

        @list_endpoint(mock_repo_class, default_order_by="created_at:desc")
        async def endpoint(pagination: dict, order_params: dict, filter_params: TaskFilterParams):
            pass

        with patch('fast_domain.endpoints.list.async_find_and_serialize') as mock_find:
            mock_find.return_value = {"items": [], "total": 0}

            await endpoint(
                pagination={},
                order_params={},  # Empty order_params
                filter_params=TaskFilterParams()
            )

            # Verify default order was applied as string (not parsed)
            call_args = mock_find.call_args
            assert call_args[0][3]["order_by"] == "created_at:desc"

    @pytest.mark.asyncio
    async def test_async_list_with_include_count(self, mock_async_repository):
        """Test async list endpoint with include_count parameter"""
        mock_repo_class = Mock(return_value=mock_async_repository)

        @list_endpoint(mock_repo_class, include_count=True)
        async def endpoint(pagination: dict, order_params: dict, filter_params: TaskFilterParams):
            pass

        with patch('fast_domain.endpoints.list.async_find_and_serialize') as mock_find:
            mock_find.return_value = {"items": [], "total": 10}

            await endpoint(
                pagination={},
                order_params={},
                filter_params=TaskFilterParams()
            )

            # Verify include_count was passed
            call_kwargs = mock_find.call_args[1]
            assert call_kwargs["include_count"] is True

    @pytest.mark.asyncio
    async def test_async_list_can_override_include_count_from_endpoint_query(self, mock_async_repository):
        """Endpoint query include_count should override decorator default."""
        mock_repo_class = Mock(return_value=mock_async_repository)

        @list_endpoint(mock_repo_class, include_count=True)
        async def endpoint(
            pagination: dict,
            order_params: dict,
            filter_params: TaskFilterParams,
            include_count: bool = True,
        ):
            pass

        with patch('fast_domain.endpoints.list.async_find_and_serialize') as mock_find:
            mock_find.return_value = {"items": [], "total": None}

            await endpoint(
                pagination={},
                order_params={},
                filter_params=TaskFilterParams(),
                include_count=False,
            )

            call_kwargs = mock_find.call_args[1]
            assert call_kwargs["include_count"] is False

    def test_async_list_hides_optional_result_param_from_signature(self, mock_async_repository):
        """_list_result is injected internally and must not be exposed to FastAPI."""
        mock_repo_class = Mock(return_value=mock_async_repository)

        @list_endpoint(mock_repo_class)
        async def endpoint(
            pagination: dict,
            order_params: dict,
            filter_params: TaskFilterParams,
            _list_result: dict = None,
        ):
            return _list_result

        sig = inspect.signature(endpoint)

        assert "_list_result" not in sig.parameters
        assert "pagination" in sig.parameters


# --- read_endpoint Tests (Async) ---


class TestReadEndpointAsync:
    """Tests for read_endpoint decorator (async version)"""

    @pytest.mark.asyncio
    async def test_async_read_without_result_param(self, mock_async_repository, mock_model):
        """Test async read endpoint without optional result parameter"""
        mock_async_repository.get_by.return_value = mock_model
        mock_repo_class = Mock(return_value=mock_async_repository)

        @read_endpoint(mock_repo_class, lookup_field="id")
        async def endpoint(task_id: int):
            pass

        result = await endpoint(task_id=1)

        assert result["item"]["id"] == 1
        assert result["item"]["title"] == "Test Task"

        # Verify async get_by was called
        mock_async_repository.get_by.assert_called_once_with("id", 1, single=True)

    @pytest.mark.asyncio
    async def test_async_read_with_optional_result_param(self, mock_async_repository, mock_model):
        """Test async read endpoint with optional result parameter"""
        mock_async_repository.get_by.return_value = mock_model
        mock_repo_class = Mock(return_value=mock_async_repository)

        @read_endpoint(mock_repo_class, lookup_field="id")
        async def endpoint(task_id: int, _item_result: dict = None):
            # Add custom field
            _item_result["item"]["custom_field"] = "custom_value"
            return _item_result

        result = await endpoint(task_id=1)

        assert result["item"]["custom_field"] == "custom_value"

    @pytest.mark.asyncio
    async def test_async_read_not_found(self, mock_async_repository):
        """Test async read endpoint when model is not found"""
        mock_async_repository.get_by.return_value = None
        mock_repo_class = Mock(return_value=mock_async_repository)

        @read_endpoint(mock_repo_class, lookup_field="id")
        async def endpoint(task_id: int):
            pass

        with pytest.raises(HTTPException) as exc_info:
            await endpoint(task_id=999)

        assert exc_info.value.status_code == 404

    @pytest.mark.asyncio
    async def test_async_read_with_custom_lookup_field(self, mock_async_repository, mock_model):
        """Test async read endpoint with custom lookup field"""
        mock_async_repository.get_by.return_value = mock_model
        mock_repo_class = Mock(return_value=mock_async_repository)

        @read_endpoint(mock_repo_class, lookup_field="key")
        async def endpoint(task_key: str):
            pass

        await endpoint(task_key="TASK-123")

        # Verify lookup_field was used
        mock_async_repository.get_by.assert_called_once_with("key", "TASK-123", single=True)


# --- create_endpoint Tests (Async) ---


class TestCreateEndpointAsync:
    """Tests for create_endpoint decorator (async version)"""

    @pytest.mark.asyncio
    async def test_async_create_without_result_param(self, mock_async_repository, mock_model):
        """Test async create endpoint without optional result parameter"""
        mock_async_repository.dict_save.return_value = mock_model
        mock_repo_class = Mock(return_value=mock_async_repository)

        @create_endpoint(mock_repo_class)
        async def endpoint(payload: TaskCreate):
            pass

        payload = TaskCreate(title="New Task", description="Description")
        result = await endpoint(payload=payload)

        assert result["item"]["id"] == 1
        assert result["item"]["title"] == "Test Task"

        # Verify async dict_save was called
        mock_async_repository.dict_save.assert_called_once()

    @pytest.mark.asyncio
    async def test_async_create_with_optional_result_param(self, mock_async_repository, mock_model):
        """Test async create endpoint with optional result parameter"""
        mock_async_repository.dict_save.return_value = mock_model
        mock_repo_class = Mock(return_value=mock_async_repository)

        @create_endpoint(mock_repo_class)
        async def endpoint(payload: TaskCreate, _created_result: dict = None):
            _created_result["item"]["created_by"] = "test_user"
            return _created_result

        payload = TaskCreate(title="New Task")
        result = await endpoint(payload=payload)

        assert result["item"]["created_by"] == "test_user"

    @pytest.mark.asyncio
    async def test_async_create_with_integrity_error(self, mock_async_repository):
        """Test async create endpoint with IntegrityError"""
        mock_async_repository.dict_save.side_effect = IntegrityError(
            "INSERT INTO tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
        )
        mock_repo_class = Mock(return_value=mock_async_repository)
        session = Mock()
        session.rollback = AsyncMock()
        session.commit = AsyncMock()

        @create_endpoint(mock_repo_class, unique_fields=["title"])
        async def endpoint(payload: TaskCreate, session=None):
            pass

        with pytest.raises(HTTPException) as exc_info:
            payload = TaskCreate(title="Duplicate Task")
            await endpoint(payload=payload, session=session)

        assert exc_info.value.status_code == 400
        assert exc_info.value.detail == "Task with this title already exists"
        session.rollback.assert_awaited_once()
        session.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_async_create_non_unique_integrity_error_propagates(
        self, mock_async_repository
    ):
        integrity_error = IntegrityError(
            "INSERT INTO tasks", {}, Exception("FOREIGN KEY constraint failed")
        )
        mock_async_repository.dict_save.side_effect = integrity_error
        mock_repo_class = Mock(return_value=mock_async_repository)
        session = Mock()
        session.rollback = AsyncMock()
        session.commit = AsyncMock()

        @create_endpoint(mock_repo_class, unique_fields=["title"])
        async def endpoint(payload: TaskCreate, session=None):
            pass

        with pytest.raises(IntegrityError) as exc_info:
            await endpoint(payload=TaskCreate(title="Invalid reference"), session=session)

        assert exc_info.value is integrity_error
        session.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_async_create_with_pre_save_validator(self, mock_async_repository, mock_model):
        """Test async create endpoint with pre_save_validator"""
        mock_async_repository.dict_save.return_value = mock_model
        mock_repo_class = Mock(return_value=mock_async_repository)

        validator_called = []

        def validator(payload, repo):
            validator_called.append(True)
            if payload.title == "Invalid":
                raise HTTPException(status_code=400, detail="Invalid title")

        @create_endpoint(mock_repo_class, pre_save_validator=validator)
        async def endpoint(payload: TaskCreate):
            pass

        # Valid payload
        payload = TaskCreate(title="Valid Task")
        await endpoint(payload=payload)
        assert len(validator_called) == 1

        # Invalid payload
        with pytest.raises(HTTPException) as exc_info:
            payload = TaskCreate(title="Invalid")
            await endpoint(payload=payload)

        assert exc_info.value.status_code == 400

    @pytest.mark.asyncio
    async def test_async_create_awaits_validator_and_does_not_commit_on_error(
        self, mock_async_repository
    ):
        mock_repo_class = Mock(return_value=mock_async_repository)
        session = Mock()
        session.commit = AsyncMock()
        validator_calls = []

        async def validator(payload, repo):
            validator_calls.append(payload.title)
            raise HTTPException(status_code=422, detail="Invalid title")

        @create_endpoint(mock_repo_class, pre_save_validator=validator)
        async def endpoint(payload: TaskCreate, session=None):
            pass

        with pytest.raises(HTTPException) as exc_info:
            await endpoint(payload=TaskCreate(title="Invalid"), session=session)

        assert exc_info.value.status_code == 422
        assert exc_info.value.detail == "Invalid title"
        assert validator_calls == ["Invalid"]
        mock_async_repository.dict_save.assert_not_awaited()
        session.commit.assert_not_awaited()


# --- update_endpoint Tests (Async) ---


class TestUpdateEndpointAsync:
    """Tests for update_endpoint decorator (async version)"""

    @pytest.mark.asyncio
    async def test_async_update_without_result_param(self, mock_async_repository, mock_model):
        """Test async update endpoint without optional result parameter"""
        mock_async_repository.get_by.return_value = mock_model
        mock_async_repository.save.return_value = mock_model
        mock_repo_class = Mock(return_value=mock_async_repository)

        @update_endpoint(mock_repo_class, lookup_field="id")
        async def endpoint(task_id: int, payload: TaskUpdate):
            pass

        with patch('fast_domain.endpoints.update.update_model_fields'):
            payload = TaskUpdate(title="Updated Task")
            result = await endpoint(task_id=1, payload=payload)

            assert result["item"]["id"] == 1

            # Verify async methods were called
            mock_async_repository.get_by.assert_called_once_with("id", 1, single=True)
            mock_async_repository.save.assert_called_once()

    @pytest.mark.asyncio
    async def test_async_update_with_optional_result_param(self, mock_async_repository, mock_model):
        """Test async update endpoint with optional result parameter"""
        mock_async_repository.get_by.return_value = mock_model
        mock_async_repository.save.return_value = mock_model
        mock_repo_class = Mock(return_value=mock_async_repository)

        @update_endpoint(mock_repo_class)
        async def endpoint(task_id: int, payload: TaskUpdate, _updated_result: dict = None):
            _updated_result["item"]["updated_by"] = "test_user"
            return _updated_result

        with patch('fast_domain.endpoints.update.update_model_fields'):
            payload = TaskUpdate(title="Updated Task")
            result = await endpoint(task_id=1, payload=payload)

            assert result["item"]["updated_by"] == "test_user"

    @pytest.mark.asyncio
    async def test_async_update_not_found(self, mock_async_repository):
        """Test async update endpoint when model is not found"""
        mock_async_repository.get_by.return_value = None
        mock_repo_class = Mock(return_value=mock_async_repository)

        @update_endpoint(mock_repo_class, lookup_field="id")
        async def endpoint(task_id: int, payload: TaskUpdate):
            pass

        with pytest.raises(HTTPException) as exc_info:
            await endpoint(task_id=999, payload=TaskUpdate(title="Updated"))

        assert exc_info.value.status_code == 404

    @pytest.mark.asyncio
    async def test_async_update_with_pre_save_validator(self, mock_async_repository, mock_model):
        """Test async update endpoint with pre_save_validator"""
        mock_async_repository.get_by.return_value = mock_model
        mock_async_repository.save.return_value = mock_model
        mock_repo_class = Mock(return_value=mock_async_repository)

        validator_called = []

        def validator(model, model_update, repo):
            validator_called.append(True)
            if model_update.title == "Invalid":
                raise HTTPException(status_code=400, detail="Invalid update")

        @update_endpoint(mock_repo_class, pre_save_validator=validator)
        async def endpoint(task_id: int, payload: TaskUpdate):
            pass

        with patch('fast_domain.endpoints.update.update_model_fields'):
            # Valid payload
            payload = TaskUpdate(title="Valid")
            await endpoint(task_id=1, payload=payload)
            assert len(validator_called) == 1

    @pytest.mark.asyncio
    async def test_async_update_awaits_async_pre_save_validator(
        self, mock_async_repository, mock_model
    ):
        mock_async_repository.get_by.return_value = mock_model
        mock_async_repository.save.return_value = mock_model
        mock_repo_class = Mock(return_value=mock_async_repository)
        session = Mock()
        session.flush = AsyncMock()
        session.rollback = AsyncMock()
        session.commit = AsyncMock()
        validator_called = []

        async def validator(model, model_update, repo):
            validator_called.append(model_update.title)

        @update_endpoint(mock_repo_class, pre_save_validator=validator)
        async def endpoint(task_id: int, payload: TaskUpdate, session=None):
            pass

        with patch("fast_domain.endpoints.update.update_model_fields"):
            await endpoint(
                task_id=1,
                payload=TaskUpdate(title="Validated"),
                session=session,
            )

        assert validator_called == ["Validated"]
        session.flush.assert_awaited_once()
        session.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_async_update_unique_violation_maps_to_bad_request_and_rolls_back(
        self, mock_async_repository, mock_model
    ):
        mock_async_repository.get_by.return_value = mock_model
        mock_async_repository.save.return_value = mock_model
        mock_repo_class = Mock(return_value=mock_async_repository)
        session = Mock()
        session.flush = AsyncMock(
            side_effect=IntegrityError(
                "UPDATE tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
            )
        )
        session.rollback = AsyncMock()
        session.commit = AsyncMock()

        @update_endpoint(mock_repo_class, unique_fields=["title"])
        async def endpoint(task_id: int, payload: TaskUpdate, session=None):
            pass

        with patch("fast_domain.endpoints.update.update_model_fields"):
            with pytest.raises(HTTPException) as exc_info:
                await endpoint(
                    task_id=1,
                    payload=TaskUpdate(title="Existing Task"),
                    session=session,
                )

        assert exc_info.value.status_code == 400
        assert exc_info.value.detail == "Task with this title already exists"
        session.rollback.assert_awaited_once()
        session.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_async_update_commit_unique_violation_maps_to_bad_request(
        self, mock_async_repository, mock_model
    ):
        mock_async_repository.get_by.return_value = mock_model
        mock_async_repository.save.return_value = mock_model
        mock_repo_class = Mock(return_value=mock_async_repository)
        session = Mock()
        session.flush = AsyncMock()
        session.commit = AsyncMock(
            side_effect=IntegrityError(
                "UPDATE tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
            )
        )
        session.rollback = AsyncMock()

        @update_endpoint(mock_repo_class, unique_fields=["title"])
        async def endpoint(task_id: int, payload: TaskUpdate, session=None):
            pass

        with patch("fast_domain.endpoints.update.update_model_fields"):
            with pytest.raises(HTTPException) as exc_info:
                await endpoint(
                    task_id=1,
                    payload=TaskUpdate(title="Existing Task"),
                    session=session,
                )

        assert exc_info.value.status_code == 400
        assert exc_info.value.detail == "Task with this title already exists"
        session.rollback.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_async_update_endpoint_integrity_error_is_not_mapped(
        self, mock_async_repository, mock_model
    ):
        integrity_error = IntegrityError(
            "UPDATE tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
        )
        mock_async_repository.get_by.return_value = mock_model
        mock_async_repository.save.return_value = mock_model
        mock_repo_class = Mock(return_value=mock_async_repository)
        session = Mock()
        session.flush = AsyncMock()
        session.rollback = AsyncMock()

        @update_endpoint(mock_repo_class, unique_fields=["title"])
        async def endpoint(
            task_id: int,
            payload: TaskUpdate,
            _updated_result: dict = None,
            session=None,
        ):
            raise integrity_error

        with patch("fast_domain.endpoints.update.update_model_fields"):
            with pytest.raises(IntegrityError) as exc_info:
                await endpoint(
                    task_id=1,
                    payload=TaskUpdate(title="Updated"),
                    session=session,
                )

        assert exc_info.value is integrity_error
        session.rollback.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_async_update_non_unique_integrity_error_propagates(
        self, mock_async_repository, mock_model
    ):
        integrity_error = IntegrityError(
            "UPDATE tasks", {}, Exception("FOREIGN KEY constraint failed")
        )
        mock_async_repository.get_by.return_value = mock_model
        mock_async_repository.save.return_value = mock_model
        mock_repo_class = Mock(return_value=mock_async_repository)
        session = Mock()
        session.flush = AsyncMock(side_effect=integrity_error)
        session.rollback = AsyncMock()

        @update_endpoint(mock_repo_class, unique_fields=["title"])
        async def endpoint(task_id: int, payload: TaskUpdate, session=None):
            pass

        with patch("fast_domain.endpoints.update.update_model_fields"):
            with pytest.raises(IntegrityError) as exc_info:
                await endpoint(
                    task_id=1,
                    payload=TaskUpdate(title="Updated"),
                    session=session,
                )

        assert exc_info.value is integrity_error


# --- delete_endpoint Tests (Async) ---


class TestDeleteEndpointAsync:
    """Tests for delete_endpoint decorator (async version)"""

    @pytest.mark.asyncio
    async def test_async_delete_without_result_param(self, mock_async_repository, mock_model):
        """Test async delete endpoint without optional result parameter"""
        mock_async_repository.get_by.return_value = mock_model
        mock_async_repository.remove.return_value = None
        mock_repo_class = Mock(return_value=mock_async_repository)

        @delete_endpoint(mock_repo_class, lookup_field="id")
        async def endpoint(task_id: int):
            pass

        result = await endpoint(task_id=1)

        assert result["message"] == "Task deleted successfully"

        # Verify async methods were called
        mock_async_repository.get_by.assert_called_once_with("id", 1, single=True)
        mock_async_repository.remove.assert_called_once_with(mock_model)

    @pytest.mark.asyncio
    async def test_async_delete_with_optional_result_param(self, mock_async_repository, mock_model):
        """Test async delete endpoint with optional result parameter"""
        mock_async_repository.get_by.return_value = mock_model
        mock_async_repository.remove.return_value = None
        mock_repo_class = Mock(return_value=mock_async_repository)

        @delete_endpoint(mock_repo_class)
        async def endpoint(task_id: int, _deleted_result: dict = None):
            _deleted_result["deleted_by"] = "test_user"
            return _deleted_result

        result = await endpoint(task_id=1)

        assert result["deleted_by"] == "test_user"

    @pytest.mark.asyncio
    async def test_async_delete_not_found(self, mock_async_repository):
        """Test async delete endpoint when model is not found"""
        mock_async_repository.get_by.return_value = None
        mock_repo_class = Mock(return_value=mock_async_repository)

        @delete_endpoint(mock_repo_class, lookup_field="id")
        async def endpoint(task_id: int):
            pass

        with pytest.raises(HTTPException) as exc_info:
            await endpoint(task_id=999)

        assert exc_info.value.status_code == 404
