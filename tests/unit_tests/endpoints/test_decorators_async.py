"""Tests for async-only CRUD endpoint decorator behavior."""

from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import HTTPException

from fast_domain.endpoints import create_endpoint, update_endpoint
from tests.unit_tests.endpoints._helpers import TaskCreate, TaskUpdate


async def test_async_create_awaits_validator_and_does_not_commit_on_error(
    mock_async_repository,
):
    repository_class = Mock(return_value=mock_async_repository)
    session = AsyncMock()
    validator_calls = []

    async def validator(payload, repository):
        validator_calls.append(payload.title)
        raise HTTPException(status_code=422, detail="Invalid title")

    @create_endpoint(repository_class, pre_save_validator=validator)
    async def endpoint(payload: TaskCreate, session=None):
        pass

    with pytest.raises(HTTPException) as exc_info:
        await endpoint(payload=TaskCreate(title="Invalid"), session=session)

    assert exc_info.value.status_code == 422
    assert exc_info.value.detail == "Invalid title"
    assert validator_calls == ["Invalid"]
    mock_async_repository.dict_save.assert_not_awaited()
    session.commit.assert_not_awaited()


async def test_async_update_awaits_async_pre_save_validator(
    mock_async_repository, mock_model
):
    mock_async_repository.get_by.return_value = mock_model
    mock_async_repository.save.return_value = mock_model
    repository_class = Mock(return_value=mock_async_repository)
    session = AsyncMock()
    validator_calls = []

    async def validator(model, model_update, repository):
        validator_calls.append(model_update.title)

    @update_endpoint(repository_class, pre_save_validator=validator)
    async def endpoint(task_id: int, payload: TaskUpdate, session=None):
        pass

    with patch("fast_domain.endpoints.update.update_model_fields"):
        await endpoint(
            task_id=1,
            payload=TaskUpdate(title="Validated"),
            session=session,
        )

    assert validator_calls == ["Validated"]
    session.flush.assert_awaited_once()
    session.commit.assert_awaited_once()
