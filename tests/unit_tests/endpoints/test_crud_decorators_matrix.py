"""Shared behavior tests for sync and async CRUD endpoint decorators."""

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from fast_domain.endpoints import (
    create_endpoint,
    delete_endpoint,
    list_endpoint,
    read_endpoint,
    update_endpoint,
)
from fast_domain.exceptions import ValidationError
from tests.unit_tests.endpoints._helpers import (
    TaskCreate,
    TaskFilterParams,
    TaskUpdate,
    create_title_validator,
    update_title_validator,
)


@dataclass
class CrudMode:
    is_async: bool
    repository: Mock
    repository_class: Mock
    endpoint: Callable[[Callable[..., Any]], Callable[..., Any]]
    session_factory: type[Mock] | type[AsyncMock]
    list_patch: str

    async def invoke(
        self, function: Callable[..., Any], *args: Any, **kwargs: Any
    ) -> Any:
        if self.is_async:
            return await function(*args, **kwargs)
        return function(*args, **kwargs)

    def assert_called_once(self, mock):
        if self.is_async:
            mock.assert_awaited_once()
        else:
            mock.assert_called_once()

    def assert_called_once_with(self, mock, *args, **kwargs):
        if self.is_async:
            mock.assert_awaited_once_with(*args, **kwargs)
        else:
            mock.assert_called_once_with(*args, **kwargs)

    def assert_not_called(self, mock):
        if self.is_async:
            mock.assert_not_awaited()
        else:
            mock.assert_not_called()


@pytest.fixture(params=("sync", "async"), ids=("sync", "async"))
def crud_mode(request, mock_repository, mock_async_repository):
    is_async = request.param == "async"
    repository = mock_async_repository if is_async else mock_repository
    repository_class = Mock(return_value=repository)

    def endpoint(function):
        if not is_async:
            return function

        @wraps(function)
        async def async_endpoint(*args, **kwargs):
            return function(*args, **kwargs)

        return async_endpoint

    return CrudMode(
        is_async=is_async,
        repository=repository,
        repository_class=repository_class,
        endpoint=endpoint,
        session_factory=AsyncMock if is_async else Mock,
        list_patch=(
            "fast_domain.endpoints.list.async_find_and_serialize"
            if is_async
            else "fast_domain.endpoints.list.find_and_serialize"
        ),
    )


async def test_list_returns_serialized_items(crud_mode):
    repository_class = crud_mode.repository_class
    result_data = {"items": [{"id": 1, "title": "Task 1"}], "total": 1}

    @list_endpoint(repository_class)
    @crud_mode.endpoint
    def endpoint(
        pagination: dict,
        order_params: dict,
        filter_params: TaskFilterParams,
    ):
        pass

    with patch(crud_mode.list_patch, return_value=result_data) as find:
        result = await crud_mode.invoke(
            endpoint,
            pagination={"offset": 0, "limit": 10},
            order_params={"order_by": None},
            filter_params=TaskFilterParams(),
        )

    assert result == result_data
    crud_mode.assert_called_once(find)


async def test_list_passes_optional_result_to_endpoint(crud_mode):
    repository_class = crud_mode.repository_class

    @list_endpoint(repository_class)
    @crud_mode.endpoint
    def endpoint(
        pagination: dict,
        order_params: dict,
        filter_params: TaskFilterParams,
        _list_result: dict = None,
    ):
        _list_result["custom_field"] = "custom_value"
        return _list_result

    with patch(crud_mode.list_patch, return_value={"items": [], "total": 0}):
        result = await crud_mode.invoke(
            endpoint,
            pagination={},
            order_params={},
            filter_params=TaskFilterParams(),
        )

    assert result["custom_field"] == "custom_value"


async def test_list_applies_default_order_by(crud_mode):
    repository_class = crud_mode.repository_class
    order_params = {}

    @list_endpoint(repository_class, default_order_by="created_at:desc")
    @crud_mode.endpoint
    def endpoint(pagination: dict, order_params: dict, filter_params: TaskFilterParams):
        pass

    with patch(crud_mode.list_patch, return_value={"items": [], "total": 0}) as find:
        await crud_mode.invoke(
            endpoint,
            pagination={},
            order_params=order_params,
            filter_params=TaskFilterParams(),
        )

    assert order_params["order_by"] == "created_at:desc"
    assert find.call_args.args[3]["order_by"] == "created_at:desc"


async def test_list_hides_optional_result_from_signature(crud_mode):
    repository_class = crud_mode.repository_class

    @list_endpoint(repository_class)
    @crud_mode.endpoint
    def endpoint(
        pagination: dict,
        order_params: dict,
        filter_params: TaskFilterParams,
        _list_result: dict = None,
    ):
        return _list_result

    signature = inspect.signature(endpoint)

    assert "_list_result" not in signature.parameters
    assert "pagination" in signature.parameters


async def test_list_passes_decorator_include_count(crud_mode):
    @list_endpoint(crud_mode.repository_class, include_count=True)
    @crud_mode.endpoint
    def endpoint(pagination: dict, order_params: dict, filter_params: TaskFilterParams):
        pass

    with patch(crud_mode.list_patch, return_value={"items": [], "total": 10}) as find:
        await crud_mode.invoke(
            endpoint,
            pagination={},
            order_params={},
            filter_params=TaskFilterParams(),
        )

    assert find.call_args.kwargs["include_count"] is True


async def test_list_requires_order_params_at_decoration(crud_mode):
    @crud_mode.endpoint
    def endpoint(pagination: dict):
        pass

    with pytest.raises(TypeError, match="order_params"):
        list_endpoint(crud_mode.repository_class)(endpoint)


async def test_list_requires_pagination_at_decoration(crud_mode):
    @crud_mode.endpoint
    def endpoint(order_params: dict):
        pass

    with pytest.raises(TypeError, match="pagination"):
        list_endpoint(crud_mode.repository_class)(endpoint)


async def test_list_include_count_query_overrides_decorator_default(crud_mode):
    repository_class = crud_mode.repository_class

    @list_endpoint(repository_class, include_count=True)
    @crud_mode.endpoint
    def endpoint(
        pagination: dict,
        order_params: dict,
        filter_params: TaskFilterParams,
        include_count: bool = True,
    ):
        pass

    with patch(crud_mode.list_patch, return_value={"items": [], "total": None}) as find:
        await crud_mode.invoke(
            endpoint,
            pagination={},
            order_params={},
            filter_params=TaskFilterParams(),
            include_count=False,
        )

    assert find.call_args.kwargs["include_count"] is False


async def test_list_uses_request_session(crud_mode):
    repository_class = crud_mode.repository_class
    session = crud_mode.session_factory()

    @list_endpoint(repository_class)
    @crud_mode.endpoint
    def endpoint(
        pagination: dict,
        order_params: dict,
        filter_params: TaskFilterParams,
        session=None,
    ):
        pass

    with patch(crud_mode.list_patch, return_value={"items": [], "total": 0}) as find:
        await crud_mode.invoke(
            endpoint,
            pagination={},
            order_params={},
            filter_params=TaskFilterParams(),
            session=session,
        )

    assert find.call_args.kwargs["session"] is session


async def test_read_returns_serialized_item(crud_mode, mock_model):
    repository = crud_mode.repository
    repository.get_by.return_value = mock_model

    @read_endpoint(crud_mode.repository_class, lookup_field="id")
    @crud_mode.endpoint
    def endpoint(task_id: int):
        pass

    result = await crud_mode.invoke(endpoint, task_id=1)

    assert result["item"]["id"] == 1
    assert result["item"]["title"] == "Test Task"
    assert "_model" not in result
    crud_mode.assert_called_once_with(repository.get_by, "id", 1, single=True)


async def test_read_passes_optional_result_to_endpoint(crud_mode, mock_model):
    crud_mode.repository.get_by.return_value = mock_model

    @read_endpoint(crud_mode.repository_class, lookup_field="id")
    @crud_mode.endpoint
    def endpoint(task_id: int, _item_result: dict = None):
        _item_result["item"]["extra_field"] = "extra_value"
        return _item_result

    result = await crud_mode.invoke(endpoint, task_id=1)

    assert result["item"]["extra_field"] == "extra_value"


async def test_read_not_found_raises_404(crud_mode):
    crud_mode.repository.get_by.return_value = None

    @read_endpoint(crud_mode.repository_class, lookup_field="id")
    @crud_mode.endpoint
    def endpoint(task_id: int):
        pass

    with pytest.raises(HTTPException) as exc_info:
        await crud_mode.invoke(endpoint, task_id=999)

    assert exc_info.value.status_code == 404
    assert "Task not found" in exc_info.value.detail


async def test_read_uses_custom_lookup_field(crud_mode, mock_model):
    crud_mode.repository.get_by.return_value = mock_model

    @read_endpoint(crud_mode.repository_class, lookup_field="key")
    @crud_mode.endpoint
    def endpoint(key: str):
        pass

    result = await crud_mode.invoke(endpoint, key="task-key-123")

    assert result["item"]["id"] == 1
    crud_mode.assert_called_once_with(
        crud_mode.repository.get_by, "key", "task-key-123", single=True
    )


async def test_read_uses_request_session(crud_mode, mock_model):
    crud_mode.repository.get_by.return_value = mock_model
    session = crud_mode.session_factory()

    @read_endpoint(crud_mode.repository_class, lookup_field="id")
    @crud_mode.endpoint
    def endpoint(task_id: int, session=None):
        pass

    await crud_mode.invoke(endpoint, task_id=1, session=session)

    crud_mode.repository_class.assert_called_once_with(session=session)


async def test_create_saves_payload(crud_mode, mock_model):
    repository = crud_mode.repository
    repository.dict_save.return_value = mock_model

    @create_endpoint(crud_mode.repository_class)
    @crud_mode.endpoint
    def endpoint(payload: TaskCreate):
        pass

    result = await crud_mode.invoke(
        endpoint,
        payload=TaskCreate(title="New Task", description="Description"),
    )

    assert result["item"]["id"] == 1
    assert result["item"]["title"] == "Test Task"
    assert "_model" not in result
    crud_mode.assert_called_once(repository.dict_save)


async def test_create_passes_optional_result_to_endpoint(crud_mode, mock_model):
    crud_mode.repository.dict_save.return_value = mock_model

    @create_endpoint(crud_mode.repository_class)
    @crud_mode.endpoint
    def endpoint(payload: TaskCreate, _created_result: dict = None):
        _created_result["item"]["created_by"] = "test_user"
        return _created_result

    result = await crud_mode.invoke(
        endpoint,
        payload=TaskCreate(title="New Task"),
    )

    assert result["item"]["created_by"] == "test_user"


async def test_create_unique_integrity_error_maps_to_bad_request(crud_mode):
    repository = crud_mode.repository
    repository.dict_save.side_effect = IntegrityError(
        "INSERT INTO tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
    )
    session = crud_mode.session_factory()

    @create_endpoint(crud_mode.repository_class, unique_fields=["title"])
    @crud_mode.endpoint
    def endpoint(payload: TaskCreate, session=None):
        pass

    with pytest.raises(HTTPException) as exc_info:
        await crud_mode.invoke(
            endpoint,
            payload=TaskCreate(title="Duplicate Task"),
            session=session,
        )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "Task with this title already exists"
    crud_mode.assert_called_once(session.rollback)
    crud_mode.assert_not_called(session.commit)


async def test_create_non_unique_integrity_error_propagates(crud_mode):
    integrity_error = IntegrityError(
        "INSERT INTO tasks", {}, Exception("NOT NULL constraint failed: tasks.title")
    )
    crud_mode.repository.dict_save.side_effect = integrity_error
    session = crud_mode.session_factory()

    @create_endpoint(crud_mode.repository_class, unique_fields=["title"])
    @crud_mode.endpoint
    def endpoint(payload: TaskCreate, session=None):
        pass

    with pytest.raises(IntegrityError) as exc_info:
        await crud_mode.invoke(
            endpoint,
            payload=TaskCreate(title="Missing required data"),
            session=session,
        )

    assert exc_info.value is integrity_error
    crud_mode.assert_not_called(session.commit)


async def test_create_runs_pre_save_validator(crud_mode, mock_model):
    crud_mode.repository.dict_save.return_value = mock_model
    validator_calls = []

    @create_endpoint(
        crud_mode.repository_class,
        pre_save_validator=create_title_validator(validator_calls, "Invalid"),
    )
    @crud_mode.endpoint
    def endpoint(payload: TaskCreate):
        pass

    result = await crud_mode.invoke(
        endpoint,
        payload=TaskCreate(title="Valid Task"),
    )
    assert result["item"]["id"] == 1
    assert validator_calls == ["Valid Task"]

    with pytest.raises(HTTPException, match="Invalid title"):
        await crud_mode.invoke(endpoint, payload=TaskCreate(title="Invalid"))
    assert validator_calls == ["Valid Task", "Invalid"]


async def test_create_uses_request_session(crud_mode, mock_model):
    crud_mode.repository.dict_save.return_value = mock_model
    session = crud_mode.session_factory()

    @create_endpoint(crud_mode.repository_class)
    @crud_mode.endpoint
    def endpoint(payload: TaskCreate, session=None):
        pass

    result = await crud_mode.invoke(
        endpoint,
        payload=TaskCreate(title="New Task"),
        session=session,
    )

    assert result["item"]["id"] == 1
    crud_mode.repository_class.assert_called_once_with(session=session)
    crud_mode.assert_called_once(session.commit)
    crud_mode.assert_called_once_with(session.refresh, mock_model)


async def test_update_saves_model(crud_mode, mock_model):
    repository = crud_mode.repository
    repository.get_by.return_value = mock_model

    @update_endpoint(crud_mode.repository_class, lookup_field="id")
    @crud_mode.endpoint
    def endpoint(task_id: int, payload: TaskUpdate):
        pass

    with patch("fast_domain.endpoints.update.update_model_fields"):
        result = await crud_mode.invoke(
            endpoint,
            task_id=1,
            payload=TaskUpdate(title="Updated Task"),
        )

    assert result["item"]["id"] == 1
    assert "_model" not in result
    crud_mode.assert_called_once_with(repository.save, mock_model)


async def test_update_passes_optional_result_to_endpoint(crud_mode, mock_model):
    crud_mode.repository.get_by.return_value = mock_model

    @update_endpoint(crud_mode.repository_class, lookup_field="id")
    @crud_mode.endpoint
    def endpoint(task_id: int, payload: TaskUpdate, _updated_result: dict = None):
        _updated_result["item"]["updated_by"] = "test_user"
        return _updated_result

    with patch("fast_domain.endpoints.update.update_model_fields"):
        result = await crud_mode.invoke(
            endpoint,
            task_id=1,
            payload=TaskUpdate(title="Updated Task"),
        )

    assert result["item"]["updated_by"] == "test_user"


async def test_update_not_found_raises_404(crud_mode):
    crud_mode.repository.get_by.return_value = None

    @update_endpoint(crud_mode.repository_class, lookup_field="id")
    @crud_mode.endpoint
    def endpoint(task_id: int, payload: TaskUpdate):
        pass

    with pytest.raises(HTTPException) as exc_info:
        await crud_mode.invoke(
            endpoint,
            task_id=999,
            payload=TaskUpdate(title="Updated"),
        )

    assert exc_info.value.status_code == 404


async def test_update_passes_array_fields(crud_mode, mock_model):
    crud_mode.repository.get_by.return_value = mock_model

    @update_endpoint(crud_mode.repository_class, array_fields=["tags"])
    @crud_mode.endpoint
    def endpoint(task_id: int, payload: TaskUpdate):
        pass

    with patch("fast_domain.endpoints.update.update_model_fields") as update_fields:
        await crud_mode.invoke(
            endpoint,
            task_id=1,
            payload=TaskUpdate(tags=["tag1", "tag2"]),
        )

    update_fields.assert_called_once()
    assert update_fields.call_args.kwargs["array_fields"] == ["tags"]


async def test_update_passes_allowed_fields(crud_mode, mock_model):
    crud_mode.repository.get_by.return_value = mock_model

    @update_endpoint(crud_mode.repository_class, allowed_fields={"title"})
    @crud_mode.endpoint
    def endpoint(task_id: int, payload: TaskUpdate):
        pass

    with patch("fast_domain.endpoints.update.update_model_fields") as update_fields:
        await crud_mode.invoke(
            endpoint,
            task_id=1,
            payload=TaskUpdate(title="Updated Task"),
        )

    assert update_fields.call_args.kwargs["allowed_fields"] == {"title"}


@pytest.mark.parametrize(
    ("allowlist_kind", "warn_expected"),
    [
        ("missing", True),
        ("declared", False),
        ("explicit", False),
        ("explicit_none", False),
    ],
)
async def test_update_allowlist_warning_matches_configuration(
    crud_mode, caplog, allowlist_kind, warn_expected
):
    class Model:
        def __init__(self):
            self.title = "Original Task"

        def to_dict(self):
            return {"title": self.title}

    if allowlist_kind == "declared":
        Model.updatable_fields = {"title"}

    model = Model()
    crud_mode.repository.get_by.return_value = model
    session = crud_mode.session_factory()
    decorator_options = {}
    if allowlist_kind == "explicit":
        decorator_options["allowed_fields"] = {"title"}
    elif allowlist_kind == "explicit_none":
        decorator_options["allowed_fields"] = None

    @update_endpoint(crud_mode.repository_class, **decorator_options)
    @crud_mode.endpoint
    def endpoint(task_id: int, payload: TaskUpdate, session=None):
        pass

    with caplog.at_level("WARNING", logger="fast_domain.dependencies"):
        first_result = await crud_mode.invoke(
            endpoint,
            task_id=1,
            payload=TaskUpdate(title="Updated Task"),
            session=session,
        )
        second_result = await crud_mode.invoke(
            endpoint,
            task_id=1,
            payload=TaskUpdate(title="Updated Again"),
            session=session,
        )

    warnings = [
        record
        for record in caplog.records
        if record.name == "fast_domain.dependencies"
    ]
    assert len(warnings) == int(warn_expected)
    if warn_expected:
        assert "Model" in warnings[0].message
        assert "updatable_fields" in warnings[0].message
    assert first_result["item"]["title"] == "Updated Task"
    assert second_result["item"]["title"] == "Updated Again"


async def test_update_allowed_field_error_maps_to_unprocessable_entity(
    crud_mode, mock_model
):
    crud_mode.repository.get_by.return_value = mock_model
    session = crud_mode.session_factory()

    @update_endpoint(crud_mode.repository_class)
    @crud_mode.endpoint
    def endpoint(task_id: int, payload: TaskUpdate, session=None):
        pass

    with patch(
        "fast_domain.endpoints.update.update_model_fields",
        side_effect=ValidationError("Fields are not allowed to be updated: internal"),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await crud_mode.invoke(
                endpoint,
                task_id=1,
                payload=TaskUpdate(title="Updated Task"),
                session=session,
            )

    assert exc_info.value.status_code == 422
    assert exc_info.value.detail == "Fields are not allowed to be updated: internal"
    crud_mode.assert_not_called(session.commit)


async def test_update_runs_pre_save_validator(crud_mode, mock_model):
    crud_mode.repository.get_by.return_value = mock_model
    validator_calls = []

    @update_endpoint(
        crud_mode.repository_class,
        pre_save_validator=update_title_validator(validator_calls, "Invalid"),
    )
    @crud_mode.endpoint
    def endpoint(task_id: int, payload: TaskUpdate):
        pass

    with patch("fast_domain.endpoints.update.update_model_fields"):
        await crud_mode.invoke(
            endpoint,
            task_id=1,
            payload=TaskUpdate(title="Valid"),
        )
        with pytest.raises(HTTPException, match="Invalid update"):
            await crud_mode.invoke(
                endpoint,
                task_id=1,
                payload=TaskUpdate(title="Invalid"),
            )

    assert validator_calls == ["Valid", "Invalid"]


async def test_update_unique_violation_maps_to_bad_request_and_rolls_back(
    crud_mode, mock_model
):
    repository = crud_mode.repository
    repository.get_by.return_value = mock_model
    repository.save.side_effect = IntegrityError(
        "UPDATE tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
    )
    session = crud_mode.session_factory()

    @update_endpoint(crud_mode.repository_class, unique_fields=["title"])
    @crud_mode.endpoint
    def endpoint(task_id: int, payload: TaskUpdate, session=None):
        pass

    with patch("fast_domain.endpoints.update.update_model_fields"):
        with pytest.raises(HTTPException) as exc_info:
            await crud_mode.invoke(
                endpoint,
                task_id=1,
                payload=TaskUpdate(title="Existing Task"),
                session=session,
            )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "Task with this title already exists"
    crud_mode.assert_called_once(session.rollback)
    crud_mode.assert_not_called(session.commit)


async def test_update_unique_violation_without_fields_uses_generic_detail(
    crud_mode, mock_model
):
    repository = crud_mode.repository
    repository.get_by.return_value = mock_model
    repository.save.side_effect = IntegrityError(
        "UPDATE tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
    )
    session = crud_mode.session_factory()

    @update_endpoint(crud_mode.repository_class)
    @crud_mode.endpoint
    def endpoint(task_id: int, payload: TaskUpdate, session=None):
        pass

    with patch("fast_domain.endpoints.update.update_model_fields"):
        with pytest.raises(HTTPException) as exc_info:
            await crud_mode.invoke(
                endpoint,
                task_id=1,
                payload=TaskUpdate(title="Existing Task"),
                session=session,
            )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "Duplicate task detected"
    crud_mode.assert_called_once(session.rollback)


async def test_update_commit_unique_violation_maps_to_bad_request(crud_mode, mock_model):
    crud_mode.repository.get_by.return_value = mock_model
    session = crud_mode.session_factory()
    session.commit.side_effect = IntegrityError(
        "UPDATE tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
    )

    @update_endpoint(crud_mode.repository_class, unique_fields=["title"])
    @crud_mode.endpoint
    def endpoint(task_id: int, payload: TaskUpdate, session=None):
        pass

    with patch("fast_domain.endpoints.update.update_model_fields"):
        with pytest.raises(HTTPException) as exc_info:
            await crud_mode.invoke(
                endpoint,
                task_id=1,
                payload=TaskUpdate(title="Existing Task"),
                session=session,
            )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "Task with this title already exists"
    crud_mode.assert_called_once(session.rollback)


async def test_update_non_unique_integrity_error_propagates(crud_mode, mock_model):
    integrity_error = IntegrityError(
        "UPDATE tasks", {}, Exception("FOREIGN KEY constraint failed")
    )
    crud_mode.repository.get_by.return_value = mock_model
    crud_mode.repository.save.side_effect = integrity_error
    session = crud_mode.session_factory()

    @update_endpoint(crud_mode.repository_class, unique_fields=["title"])
    @crud_mode.endpoint
    def endpoint(task_id: int, payload: TaskUpdate, session=None):
        pass

    with patch("fast_domain.endpoints.update.update_model_fields"):
        with pytest.raises(IntegrityError) as exc_info:
            await crud_mode.invoke(
                endpoint,
                task_id=1,
                payload=TaskUpdate(title="Updated"),
                session=session,
            )

    assert exc_info.value is integrity_error


async def test_update_endpoint_integrity_error_is_not_mapped(crud_mode, mock_model):
    integrity_error = IntegrityError(
        "UPDATE tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
    )
    crud_mode.repository.get_by.return_value = mock_model
    session = crud_mode.session_factory()

    @update_endpoint(crud_mode.repository_class, unique_fields=["title"])
    @crud_mode.endpoint
    def endpoint(
        task_id: int,
        payload: TaskUpdate,
        _updated_result: dict = None,
        session=None,
    ):
        raise integrity_error

    with patch("fast_domain.endpoints.update.update_model_fields"):
        with pytest.raises(IntegrityError) as exc_info:
            await crud_mode.invoke(
                endpoint,
                task_id=1,
                payload=TaskUpdate(title="Updated"),
                session=session,
            )

    assert exc_info.value is integrity_error
    crud_mode.assert_not_called(session.rollback)


async def test_update_uses_request_session(crud_mode, mock_model):
    crud_mode.repository.get_by.return_value = mock_model
    session = crud_mode.session_factory()

    @update_endpoint(crud_mode.repository_class)
    @crud_mode.endpoint
    def endpoint(task_id: int, payload: TaskUpdate, session=None):
        pass

    with patch("fast_domain.endpoints.update.update_model_fields"):
        result = await crud_mode.invoke(
            endpoint,
            task_id=1,
            payload=TaskUpdate(title="Updated"),
            session=session,
        )

    crud_mode.repository_class.assert_called_once_with(session=session)
    assert result is not None
    assert "item" in result
    crud_mode.assert_called_once(session.commit)


@pytest.mark.parametrize("hook", ("no_hook", "hook_returns_none", "hook_keeps_model"))
async def test_update_does_not_refresh_request_session(crud_mode, mock_model, hook):
    """The result has lost ``_model`` before the commit, so nothing is refreshed."""
    crud_mode.repository.get_by.return_value = mock_model
    session = crud_mode.session_factory()

    if hook == "no_hook":

        @update_endpoint(crud_mode.repository_class)
        @crud_mode.endpoint
        def endpoint(task_id: int, payload: TaskUpdate, session=None):
            pass

    elif hook == "hook_returns_none":

        @update_endpoint(crud_mode.repository_class)
        @crud_mode.endpoint
        def endpoint(
            task_id: int,
            payload: TaskUpdate,
            session=None,
            _updated_result: dict = None,
        ):
            assert _updated_result["_model"] is mock_model

    else:

        @update_endpoint(crud_mode.repository_class)
        @crud_mode.endpoint
        def endpoint(
            task_id: int,
            payload: TaskUpdate,
            session=None,
            _updated_result: dict = None,
        ):
            return {
                "item": _updated_result["item"],
                "_model": _updated_result["_model"],
            }

    with patch("fast_domain.endpoints.update.update_model_fields"):
        result = await crud_mode.invoke(
            endpoint,
            task_id=1,
            payload=TaskUpdate(title="Updated"),
            session=session,
        )

    assert result["item"]["id"] == 1
    assert "_model" not in result
    crud_mode.assert_called_once(session.commit)
    session.refresh.assert_not_called()


async def test_delete_returns_deleted_item(crud_mode, mock_model):
    repository = crud_mode.repository
    repository.get_by.return_value = mock_model

    @delete_endpoint(crud_mode.repository_class, lookup_field="id")
    @crud_mode.endpoint
    def endpoint(task_id: int):
        pass

    result = await crud_mode.invoke(endpoint, task_id=1)

    assert result["item"]["id"] == 1
    assert result["success"] is True
    assert "Task deleted successfully" in result["message"]
    assert "_model" not in result
    crud_mode.assert_called_once_with(repository.remove, mock_model)


async def test_delete_passes_optional_result_to_endpoint(crud_mode, mock_model):
    crud_mode.repository.get_by.return_value = mock_model

    @delete_endpoint(crud_mode.repository_class, lookup_field="id")
    @crud_mode.endpoint
    def endpoint(task_id: int, _deleted_result: dict = None):
        _deleted_result["deleted_by"] = "test_user"
        return _deleted_result

    result = await crud_mode.invoke(endpoint, task_id=1)

    assert result["deleted_by"] == "test_user"


async def test_delete_not_found_raises_404(crud_mode):
    crud_mode.repository.get_by.return_value = None

    @delete_endpoint(crud_mode.repository_class, lookup_field="id")
    @crud_mode.endpoint
    def endpoint(task_id: int):
        pass

    with pytest.raises(HTTPException) as exc_info:
        await crud_mode.invoke(endpoint, task_id=999)

    assert exc_info.value.status_code == 404


async def test_delete_uses_custom_lookup_field(crud_mode, mock_model):
    crud_mode.repository.get_by.return_value = mock_model

    @delete_endpoint(crud_mode.repository_class, lookup_field="key")
    @crud_mode.endpoint
    def endpoint(key: str):
        pass

    result = await crud_mode.invoke(endpoint, key="task-key-123")

    assert result["item"]["id"] == 1
    crud_mode.assert_called_once_with(
        crud_mode.repository.get_by, "key", "task-key-123", single=True
    )


async def test_delete_uses_request_session(crud_mode, mock_model):
    crud_mode.repository.get_by.return_value = mock_model
    session = crud_mode.session_factory()

    @delete_endpoint(crud_mode.repository_class)
    @crud_mode.endpoint
    def endpoint(task_id: int, session=None):
        pass

    await crud_mode.invoke(endpoint, task_id=1, session=session)

    crud_mode.repository_class.assert_called_once_with(session=session)
    crud_mode.assert_called_once(session.commit)
