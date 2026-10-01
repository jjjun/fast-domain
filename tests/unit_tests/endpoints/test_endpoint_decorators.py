"""Tests for CRUD endpoint decorators.

This test module validates that all decorator functions work correctly:
- list_endpoint: List retrieval with pagination, filtering, sorting
- read_endpoint: Single item retrieval with lookup field
- create_endpoint: Item creation with validation
- update_endpoint: Item update with field handling
- delete_endpoint: Item deletion

Test Strategy:
- Uses test models (Task) with repom's BaseRepository
- Validates decorator behavior without FastAPI integration
- Tests Optional Result Pattern (_list_result, _item_result, etc.)
- Verifies error handling (404, 400, IntegrityError)
"""

import inspect
from unittest.mock import Mock, patch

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
def mock_repository():
    """Mock repository for testing"""
    repo = Mock()
    repo.model = Mock()
    repo.model.__name__ = "Task"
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


# --- list_endpoint Tests ---


class TestListEndpoint:
    """Tests for list_endpoint decorator"""

    def test_basic_list_without_result_param(self, mock_repository):
        """Test list endpoint without optional result parameter"""
        mock_repo_class = Mock(return_value=mock_repository)

        @list_endpoint(mock_repo_class)
        def endpoint(pagination: dict, order_params: dict, filter_params: TaskFilterParams):
            pass

        # Mock find_and_serialize
        with patch('fast_domain.endpoints.list.find_and_serialize') as mock_find:
            mock_find.return_value = {
                "items": [{"id": 1, "title": "Task 1"}],
                "total": 1
            }

            result = endpoint(
                pagination={"offset": 0, "limit": 10},
                order_params={"order_by": None},
                filter_params=TaskFilterParams()
            )

            assert result["items"] == [{"id": 1, "title": "Task 1"}]
            assert result["total"] == 1
            mock_find.assert_called_once()

    def test_list_with_result_param_modification(self, mock_repository):
        """Test list endpoint with optional result parameter for modification"""
        mock_repo_class = Mock(return_value=mock_repository)

        @list_endpoint(mock_repo_class)
        def endpoint(
            pagination: dict,
            order_params: dict,
            filter_params: TaskFilterParams,
            _list_result: dict = None
        ):
            # Modify result
            _list_result["custom_field"] = "custom_value"
            return _list_result

        with patch('fast_domain.endpoints.list.find_and_serialize') as mock_find:
            mock_find.return_value = {
                "items": [{"id": 1, "title": "Task 1"}],
                "total": 1
            }

            result = endpoint(
                pagination={"offset": 0, "limit": 10},
                order_params={"order_by": None},
                filter_params=TaskFilterParams()
            )

            assert result["custom_field"] == "custom_value"

    def test_list_with_default_order_by(self, mock_repository):
        """Test list endpoint with default_order_by parameter

        Note: default_order_by is now passed as a string directly to repom.
        repom will handle parsing internally via set_find_option().
        """
        mock_repo_class = Mock(return_value=mock_repository)

        @list_endpoint(mock_repo_class, default_order_by="created_at:desc")
        def endpoint(pagination: dict, order_params: dict, filter_params: TaskFilterParams):
            pass

        with patch('fast_domain.endpoints.list.find_and_serialize') as mock_find:
            mock_find.return_value = {"items": [], "total": 0}

            # Start with empty order_params (no order_by)
            order_params_input = {}
            endpoint(
                pagination={"offset": 0, "limit": 10},
                order_params=order_params_input,
                filter_params=TaskFilterParams()
            )

            # Verify default_order_by was applied to the order_params dict
            assert order_params_input["order_by"] == "created_at:desc"

    def test_list_requires_order_params_at_decoration(self, mock_repository):
        with pytest.raises(TypeError, match="order_params"):

            @list_endpoint(mock_repository, default_order_by="created_at:desc")
            def endpoint(pagination: dict):
                pass

    def test_list_requires_pagination_at_decoration(self, mock_repository):
        with pytest.raises(TypeError, match="pagination"):

            @list_endpoint(mock_repository)
            def endpoint(order_params: dict):
                pass

    def test_list_uses_request_session(self, mock_repository):
        """Ensure list_endpoint passes through the injected session"""
        mock_repo_class = Mock(return_value=mock_repository)
        session = object()

        @list_endpoint(mock_repo_class)
        def endpoint(
            pagination: dict,
            order_params: dict,
            filter_params: TaskFilterParams,
            session=None,
        ):
            pass

        with patch('fast_domain.endpoints.list.find_and_serialize') as mock_find:
            mock_find.return_value = {"items": [], "total": 0}

            endpoint(
                pagination={"offset": 0, "limit": 10},
                order_params={"order_by": None},
                filter_params=TaskFilterParams(),
                session=session,
            )

            assert mock_find.call_args.kwargs["session"] is session

    def test_list_hides_optional_result_param_from_signature(self, mock_repository):
        """_list_result is injected internally and must not be exposed to FastAPI."""
        mock_repo_class = Mock(return_value=mock_repository)

        @list_endpoint(mock_repo_class)
        def endpoint(
            pagination: dict,
            order_params: dict,
            filter_params: TaskFilterParams,
            _list_result: dict = None,
        ):
            return _list_result

        sig = inspect.signature(endpoint)

        assert "_list_result" not in sig.parameters
        assert "pagination" in sig.parameters


# --- read_endpoint Tests ---


class TestReadEndpoint:
    """Tests for read_endpoint decorator"""

    def test_basic_read_without_result_param(self, mock_repository, mock_model):
        """Test read endpoint without optional result parameter"""
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)

        @read_endpoint(mock_repo_class, lookup_field="id")
        def endpoint(task_id: int):
            pass

        result = endpoint(task_id=1)

        assert result["item"]["id"] == 1
        assert result["item"]["title"] == "Test Task"
        assert "_model" not in result  # Should be removed by decorator
        mock_repository.get_by.assert_called_once_with("id", 1, single=True)

    def test_read_with_result_param_modification(self, mock_repository, mock_model):
        """Test read endpoint with optional result parameter for modification"""
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)

        @read_endpoint(mock_repo_class, lookup_field="id")
        def endpoint(task_id: int, _item_result: dict = None):
            _item_result["item"]["extra_field"] = "extra_value"
            return _item_result

        result = endpoint(task_id=1)

        assert result["item"]["extra_field"] == "extra_value"

    def test_read_not_found(self, mock_repository):
        """Test read endpoint when model is not found"""
        mock_repository.get_by = Mock(return_value=None)
        mock_repo_class = Mock(return_value=mock_repository)

        @read_endpoint(mock_repo_class, lookup_field="id")
        def endpoint(task_id: int):
            pass

        with pytest.raises(HTTPException) as exc_info:
            endpoint(task_id=999)

        assert exc_info.value.status_code == 404
        assert "Task not found" in exc_info.value.detail

    def test_read_with_custom_lookup_field(self, mock_repository, mock_model):
        """Test read endpoint with custom lookup field"""
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)

        @read_endpoint(mock_repo_class, lookup_field="key")
        def endpoint(key: str):
            pass

        result = endpoint(key="task-key-123")

        assert result["item"]["id"] == 1
        mock_repository.get_by.assert_called_once_with("key", "task-key-123", single=True)

    def test_read_uses_request_session(self, mock_repository, mock_model):
        """Ensure read_endpoint instantiates repository with provided session"""
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)
        session = object()

        @read_endpoint(mock_repo_class, lookup_field="id")
        def endpoint(task_id: int, session=None):
            pass

        endpoint(task_id=1, session=session)

        mock_repo_class.assert_called_once_with(session=session)


# --- create_endpoint Tests ---


class TestCreateEndpoint:
    """Tests for create_endpoint decorator"""

    def test_basic_create_without_result_param(self, mock_repository, mock_model):
        """Test create endpoint without optional result parameter"""
        mock_repository.dict_save = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)

        @create_endpoint(mock_repo_class)
        def endpoint(payload: TaskCreate):
            pass

        payload = TaskCreate(title="New Task", description="Description")
        result = endpoint(payload=payload)

        assert result["item"]["id"] == 1
        assert result["item"]["title"] == "Test Task"
        assert "_model" not in result  # Should be removed by decorator
        mock_repository.dict_save.assert_called_once()

    def test_create_with_result_param_modification(self, mock_repository, mock_model):
        """Test create endpoint with optional result parameter for modification"""
        mock_repository.dict_save = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)

        @create_endpoint(mock_repo_class)
        def endpoint(payload: TaskCreate, _created_result: dict = None):
            _created_result["item"]["created_by"] = "test_user"
            return _created_result

        payload = TaskCreate(title="New Task")
        result = endpoint(payload=payload)

        assert result["item"]["created_by"] == "test_user"

    def test_create_with_unique_constraint_violation(self, mock_repository):
        """Test create endpoint with unique constraint violation"""
        mock_repository.dict_save = Mock(
            side_effect=IntegrityError(
                "INSERT INTO tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
            )
        )
        mock_repo_class = Mock(return_value=mock_repository)
        session = Mock()

        @create_endpoint(mock_repo_class, unique_fields=["title"])
        def endpoint(payload: TaskCreate, session=None):
            pass

        payload = TaskCreate(title="Duplicate Task")

        with pytest.raises(HTTPException) as exc_info:
            endpoint(payload=payload, session=session)

        assert exc_info.value.status_code == 400
        assert exc_info.value.detail == "Task with this title already exists"
        session.rollback.assert_called_once()
        session.commit.assert_not_called()

    def test_create_non_unique_integrity_error_propagates(self, mock_repository):
        integrity_error = IntegrityError(
            "INSERT INTO tasks", {}, Exception("NOT NULL constraint failed: tasks.title")
        )
        mock_repository.dict_save = Mock(side_effect=integrity_error)
        mock_repo_class = Mock(return_value=mock_repository)
        session = Mock()

        @create_endpoint(mock_repo_class, unique_fields=["title"])
        def endpoint(payload: TaskCreate, session=None):
            pass

        with pytest.raises(IntegrityError) as exc_info:
            endpoint(payload=TaskCreate(title="Missing required data"), session=session)

        assert exc_info.value is integrity_error
        session.commit.assert_not_called()

    def test_create_with_pre_save_validator(self, mock_repository, mock_model):
        """Test create endpoint with pre_save_validator"""
        mock_repository.dict_save = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)

        validator_called = []

        def validator(payload, repo):
            validator_called.append(True)
            if payload.title == "Invalid":
                raise HTTPException(status_code=400, detail="Invalid title")

        @create_endpoint(mock_repo_class, pre_save_validator=validator)
        def endpoint(payload: TaskCreate):
            pass

        # Valid payload
        payload = TaskCreate(title="Valid Task")
        result = endpoint(payload=payload)
        assert len(validator_called) == 1
        assert result["item"]["id"] == 1

        # Invalid payload
        with pytest.raises(HTTPException) as exc_info:
            endpoint(payload=TaskCreate(title="Invalid"))

        assert exc_info.value.status_code == 400
        assert "Invalid title" in exc_info.value.detail

    def test_sync_create_rejects_async_pre_save_validator(self, mock_repository):
        mock_repository.dict_save = Mock()
        mock_repo_class = Mock(return_value=mock_repository)

        async def validator(payload, repo):
            pass

        @create_endpoint(mock_repo_class, pre_save_validator=validator)
        def endpoint(payload: TaskCreate):
            pass

        with pytest.raises(TypeError, match="use an async endpoint"):
            endpoint(payload=TaskCreate(title="New Task"))

        mock_repository.dict_save.assert_not_called()

    def test_create_uses_request_session(self, mock_repository, mock_model):
        """Ensure create_endpoint instantiates repository with provided session"""
        mock_repository.dict_save = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)
        session = Mock()

        @create_endpoint(mock_repo_class)
        def endpoint(payload: TaskCreate, session=None):
            pass

        payload = TaskCreate(title="New Task")
        endpoint(payload=payload, session=session)

        mock_repo_class.assert_called_once_with(session=session)
        # 外部セッション使用時は commit & refresh が呼ばれる
        session.commit.assert_called_once()
        session.refresh.assert_called_once()


# --- update_endpoint Tests ---


class TestUpdateEndpoint:
    """Tests for update_endpoint decorator"""

    def test_basic_update_without_result_param(self, mock_repository, mock_model):
        """Test update endpoint without optional result parameter"""
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.save = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)

        @update_endpoint(mock_repo_class, lookup_field="id")
        def endpoint(task_id: int, payload: TaskUpdate):
            pass

        with patch('fast_domain.endpoints.update.update_model_fields'):
            payload = TaskUpdate(title="Updated Task")
            result = endpoint(task_id=1, payload=payload)

            assert result["item"]["id"] == 1
            assert "_model" not in result
            mock_repository.save.assert_called_once()

    def test_update_with_result_param_modification(self, mock_repository, mock_model):
        """Test update endpoint with optional result parameter for modification"""
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.save = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)

        @update_endpoint(mock_repo_class, lookup_field="id")
        def endpoint(task_id: int, payload: TaskUpdate, _updated_result: dict = None):
            _updated_result["item"]["updated_by"] = "test_user"
            return _updated_result

        with patch('fast_domain.endpoints.update.update_model_fields'):
            payload = TaskUpdate(title="Updated Task")
            result = endpoint(task_id=1, payload=payload)

            assert result["item"]["updated_by"] == "test_user"

    def test_update_not_found(self, mock_repository):
        """Test update endpoint when model is not found"""
        mock_repository.get_by = Mock(return_value=None)
        mock_repo_class = Mock(return_value=mock_repository)

        @update_endpoint(mock_repo_class, lookup_field="id")
        def endpoint(task_id: int, payload: TaskUpdate):
            pass

        with pytest.raises(HTTPException) as exc_info:
            endpoint(task_id=999, payload=TaskUpdate(title="Updated"))

        assert exc_info.value.status_code == 404

    def test_update_with_array_fields(self, mock_repository, mock_model):
        """Test update endpoint with array_fields parameter"""
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.save = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)

        @update_endpoint(mock_repo_class, array_fields=["tags"])
        def endpoint(task_id: int, payload: TaskUpdate):
            pass

        with patch('fast_domain.endpoints.update.update_model_fields') as mock_update:
            payload = TaskUpdate(tags=["tag1", "tag2"])
            endpoint(task_id=1, payload=payload)

            # Verify array_fields was passed to update_model_fields
            mock_update.assert_called_once()
            call_kwargs = mock_update.call_args[1]
            assert call_kwargs.get("array_fields") == ["tags"]

    def test_update_with_pre_save_validator(self, mock_repository, mock_model):
        """Test update endpoint with pre_save_validator"""
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.save = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)

        validator_called = []

        def validator(model, model_update, repo):
            validator_called.append(True)
            if model_update.title == "Invalid":
                raise HTTPException(status_code=400, detail="Invalid update")

        @update_endpoint(mock_repo_class, pre_save_validator=validator)
        def endpoint(task_id: int, payload: TaskUpdate):
            pass

        with patch('fast_domain.endpoints.update.update_model_fields'):
            # Valid payload
            payload = TaskUpdate(title="Valid")
            endpoint(task_id=1, payload=payload)
            assert len(validator_called) == 1

            # Invalid payload
            with pytest.raises(HTTPException) as exc_info:
                endpoint(task_id=1, payload=TaskUpdate(title="Invalid"))

            assert exc_info.value.status_code == 400

    def test_update_unique_violation_maps_to_bad_request_and_rolls_back(
        self, mock_repository, mock_model
    ):
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.save = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)
        session = Mock()
        session.flush.side_effect = IntegrityError(
            "UPDATE tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
        )

        @update_endpoint(mock_repo_class, unique_fields=["title"])
        def endpoint(task_id: int, payload: TaskUpdate, session=None):
            pass

        with patch("fast_domain.endpoints.update.update_model_fields"):
            with pytest.raises(HTTPException) as exc_info:
                endpoint(
                    task_id=1,
                    payload=TaskUpdate(title="Existing Task"),
                    session=session,
                )

        assert exc_info.value.status_code == 400
        assert exc_info.value.detail == "Task with this title already exists"
        session.rollback.assert_called_once()
        session.commit.assert_not_called()

    def test_update_unique_violation_without_fields_uses_generic_detail(
        self, mock_repository, mock_model
    ):
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.save = Mock(
            side_effect=IntegrityError(
                "UPDATE tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
            )
        )
        mock_repo_class = Mock(return_value=mock_repository)
        session = Mock()

        @update_endpoint(mock_repo_class)
        def endpoint(task_id: int, payload: TaskUpdate, session=None):
            pass

        with patch("fast_domain.endpoints.update.update_model_fields"):
            with pytest.raises(HTTPException) as exc_info:
                endpoint(task_id=1, payload=TaskUpdate(title="Existing Task"), session=session)

        assert exc_info.value.status_code == 400
        assert exc_info.value.detail == "Duplicate task detected"
        session.rollback.assert_called_once()

    def test_update_commit_unique_violation_maps_to_bad_request(
        self, mock_repository, mock_model
    ):
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.save = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)
        session = Mock()
        session.commit.side_effect = IntegrityError(
            "UPDATE tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
        )

        @update_endpoint(mock_repo_class, unique_fields=["title"])
        def endpoint(task_id: int, payload: TaskUpdate, session=None):
            pass

        with patch("fast_domain.endpoints.update.update_model_fields"):
            with pytest.raises(HTTPException) as exc_info:
                endpoint(task_id=1, payload=TaskUpdate(title="Existing Task"), session=session)

        assert exc_info.value.status_code == 400
        assert exc_info.value.detail == "Task with this title already exists"
        session.rollback.assert_called_once()

    def test_update_non_unique_integrity_error_propagates(self, mock_repository, mock_model):
        integrity_error = IntegrityError(
            "UPDATE tasks", {}, Exception("FOREIGN KEY constraint failed")
        )
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.save = Mock(side_effect=integrity_error)
        mock_repo_class = Mock(return_value=mock_repository)
        session = Mock()

        @update_endpoint(mock_repo_class, unique_fields=["title"])
        def endpoint(task_id: int, payload: TaskUpdate, session=None):
            pass

        with patch("fast_domain.endpoints.update.update_model_fields"):
            with pytest.raises(IntegrityError) as exc_info:
                endpoint(task_id=1, payload=TaskUpdate(title="Updated"), session=session)

        assert exc_info.value is integrity_error

    def test_update_endpoint_integrity_error_is_not_mapped(self, mock_repository, mock_model):
        integrity_error = IntegrityError(
            "UPDATE tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
        )
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.save = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)
        session = Mock()

        @update_endpoint(mock_repo_class, unique_fields=["title"])
        def endpoint(task_id: int, payload: TaskUpdate, _updated_result: dict = None, session=None):
            raise integrity_error

        with patch("fast_domain.endpoints.update.update_model_fields"):
            with pytest.raises(IntegrityError) as exc_info:
                endpoint(task_id=1, payload=TaskUpdate(title="Updated"), session=session)

        assert exc_info.value is integrity_error
        session.rollback.assert_not_called()

    def test_sync_update_rejects_async_pre_save_validator(self, mock_repository, mock_model):
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.save = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)

        async def validator(model, model_update, repo):
            pass

        @update_endpoint(mock_repo_class, pre_save_validator=validator)
        def endpoint(task_id: int, payload: TaskUpdate):
            pass

        with pytest.raises(TypeError, match="use an async endpoint"):
            endpoint(task_id=1, payload=TaskUpdate(title="Updated"))

    def test_update_uses_request_session(self, mock_repository, mock_model):
        """Ensure update_endpoint instantiates repository with provided session"""
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.save = Mock(return_value=mock_model)
        mock_repo_class = Mock(return_value=mock_repository)
        session = Mock()

        @update_endpoint(mock_repo_class)
        def endpoint(task_id: int, payload: TaskUpdate, session=None):
            pass

        with patch('fast_domain.endpoints.update.update_model_fields'):
            payload = TaskUpdate(title="Updated")
            result = endpoint(task_id=1, payload=payload, session=session)

        mock_repo_class.assert_called_once_with(session=session)
        # 外部セッション使用時は commit が呼ばれる
        session.commit.assert_called_once()
        # Optional Result Pattern を使わない場合、デコレータが自動的に結果を返す
        assert result is not None
        assert "item" in result


# --- delete_endpoint Tests ---


class TestDeleteEndpoint:
    """Tests for delete_endpoint decorator"""

    def test_basic_delete_without_result_param(self, mock_repository, mock_model):
        """Test delete endpoint without optional result parameter"""
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.remove = Mock()
        mock_repo_class = Mock(return_value=mock_repository)

        @delete_endpoint(mock_repo_class, lookup_field="id")
        def endpoint(task_id: int):
            pass

        result = endpoint(task_id=1)

        assert result["item"]["id"] == 1
        assert result["success"] is True
        assert "Task deleted successfully" in result["message"]
        assert "_model" not in result
        mock_repository.remove.assert_called_once_with(mock_model)

    def test_delete_with_result_param_modification(self, mock_repository, mock_model):
        """Test delete endpoint with optional result parameter for modification"""
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.remove = Mock()
        mock_repo_class = Mock(return_value=mock_repository)

        @delete_endpoint(mock_repo_class, lookup_field="id")
        def endpoint(task_id: int, _deleted_result: dict = None):
            _deleted_result["deleted_by"] = "test_user"
            return _deleted_result

        result = endpoint(task_id=1)

        assert result["deleted_by"] == "test_user"

    def test_delete_not_found(self, mock_repository):
        """Test delete endpoint when model is not found"""
        mock_repository.get_by = Mock(return_value=None)
        mock_repo_class = Mock(return_value=mock_repository)

        @delete_endpoint(mock_repo_class, lookup_field="id")
        def endpoint(task_id: int):
            pass

        with pytest.raises(HTTPException) as exc_info:
            endpoint(task_id=999)

        assert exc_info.value.status_code == 404

    def test_delete_with_custom_lookup_field(self, mock_repository, mock_model):
        """Test delete endpoint with custom lookup field"""
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.remove = Mock()
        mock_repo_class = Mock(return_value=mock_repository)

        @delete_endpoint(mock_repo_class, lookup_field="key")
        def endpoint(key: str):
            pass

        result = endpoint(key="task-key-123")

        assert result["item"]["id"] == 1
        mock_repository.get_by.assert_called_once_with("key", "task-key-123", single=True)

    def test_delete_uses_request_session(self, mock_repository, mock_model):
        """Ensure delete_endpoint instantiates repository with provided session"""
        mock_repository.get_by = Mock(return_value=mock_model)
        mock_repository.remove = Mock()
        mock_repo_class = Mock(return_value=mock_repository)
        session = Mock()

        @delete_endpoint(mock_repo_class)
        def endpoint(task_id: int, session=None):
            pass

        endpoint(task_id=1, session=session)

        mock_repo_class.assert_called_once_with(session=session)
        # 外部セッション使用時は commit が呼ばれる
        session.commit.assert_called_once()


# --- Helper Function Tests ---


class TestHelperFunctions:
    """Tests for internal helper functions"""

    def test_endpoint_package_exports_only_public_decorators(self):
        """Private helpers stay available from base.py but not package exports."""
        import fast_domain.endpoints as endpoints

        assert endpoints.__all__ == [
            "list_endpoint",
            "read_endpoint",
            "create_endpoint",
            "update_endpoint",
            "delete_endpoint",
        ]
        assert not hasattr(endpoints, "_call_with_optional_result")

    def test_hide_parameter_from_signature(self):
        """Test that _hide_parameter_from_signature correctly modifies signature"""
        import inspect

        from fast_domain.endpoints.base import _hide_parameter_from_signature

        def test_func(a: int, b: str, _hidden: dict = None):
            pass

        original_sig = inspect.signature(test_func)
        assert "_hidden" in original_sig.parameters

        # Hide the parameter
        _hide_parameter_from_signature(test_func, "_hidden")

        new_sig = inspect.signature(test_func)
        assert "_hidden" not in new_sig.parameters
        assert "a" in new_sig.parameters
        assert "b" in new_sig.parameters

    def test_call_with_optional_result_no_param(self):
        """Test _call_with_optional_result when function doesn't have result param"""
        import inspect

        from fast_domain.endpoints.base import _call_with_optional_result

        def test_func():
            pass

        sig = inspect.signature(test_func)
        result = {"item": {"id": 1}, "_model": "model_instance"}

        final_result = _call_with_optional_result(
            test_func, sig, "_result", result, (), {}, remove_model=True
        )

        assert final_result["item"]["id"] == 1
        assert "_model" not in final_result

    def test_call_with_optional_result_with_param(self):
        """Test _call_with_optional_result when function has result param"""
        import inspect

        from fast_domain.endpoints.base import _call_with_optional_result

        def test_func(_result: dict = None):
            _result["custom"] = "value"
            return _result

        sig = inspect.signature(test_func)
        result = {"item": {"id": 1}}

        final_result = _call_with_optional_result(
            test_func, sig, "_result", result, (), {}, remove_model=False
        )

        assert final_result["custom"] == "value"
        assert final_result["item"]["id"] == 1
