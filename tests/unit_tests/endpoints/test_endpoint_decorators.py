"""Tests for sync-only CRUD endpoint decorator behavior."""

import inspect
from unittest.mock import Mock

import pytest

from fast_domain.endpoints import create_endpoint, update_endpoint
from tests.unit_tests.endpoints._helpers import TaskCreate, TaskUpdate


def test_sync_create_rejects_async_pre_save_validator(mock_repository):
    mock_repo_class = Mock(return_value=mock_repository)

    async def validator(payload, repo):
        pass

    @create_endpoint(mock_repo_class, pre_save_validator=validator)
    def endpoint(payload: TaskCreate):
        pass

    with pytest.raises(TypeError, match="use an async endpoint"):
        endpoint(payload=TaskCreate(title="New Task"))

    mock_repository.dict_save.assert_not_called()


def test_sync_update_rejects_async_pre_save_validator(mock_repository, mock_model):
    mock_repository.get_by.return_value = mock_model
    mock_repository.save.return_value = mock_model
    mock_repo_class = Mock(return_value=mock_repository)

    async def validator(model, model_update, repo):
        pass

    @update_endpoint(mock_repo_class, pre_save_validator=validator)
    def endpoint(task_id: int, payload: TaskUpdate):
        pass

    with pytest.raises(TypeError, match="use an async endpoint"):
        endpoint(task_id=1, payload=TaskUpdate(title="Updated"))


class TestHelperFunctions:
    def test_endpoint_package_exports_only_public_decorators(self):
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
        from fast_domain.endpoints.base import _hide_parameter_from_signature

        def endpoint(a: int, b: str, _hidden: dict = None):
            pass

        assert "_hidden" in inspect.signature(endpoint).parameters

        _hide_parameter_from_signature(endpoint, "_hidden")

        signature = inspect.signature(endpoint)
        assert "_hidden" not in signature.parameters
        assert "a" in signature.parameters
        assert "b" in signature.parameters

    def test_call_with_optional_result_no_param(self):
        from fast_domain.endpoints.base import _call_with_optional_result

        def endpoint():
            pass

        result = {"item": {"id": 1}, "_model": "model_instance"}
        final_result = _call_with_optional_result(
            endpoint,
            inspect.signature(endpoint),
            "_result",
            result,
            (),
            {},
            remove_model=True,
        )

        assert final_result["item"]["id"] == 1
        assert "_model" not in final_result

    def test_call_with_optional_result_with_param(self):
        from fast_domain.endpoints.base import _call_with_optional_result

        def endpoint(_result: dict = None):
            _result["custom"] = "value"
            return _result

        result = {"item": {"id": 1}}
        final_result = _call_with_optional_result(
            endpoint,
            inspect.signature(endpoint),
            "_result",
            result,
            (),
            {},
            remove_model=False,
        )

        assert final_result["custom"] == "value"
        assert final_result["item"]["id"] == 1
