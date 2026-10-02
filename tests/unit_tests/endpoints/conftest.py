from unittest.mock import AsyncMock, Mock

import pytest


@pytest.fixture
def mock_repository():
    """Mock repository for sync decorator tests."""
    repo = Mock()
    repo.model = Mock()
    repo.model.__name__ = "Task"
    return repo


@pytest.fixture
def mock_async_repository():
    """Mock repository for async decorator tests."""
    repo = Mock()
    repo.model = Mock()
    repo.model.__name__ = "Task"
    repo.get_by = AsyncMock()
    repo.dict_save = AsyncMock()
    repo.save = AsyncMock()
    repo.remove = AsyncMock()
    return repo


@pytest.fixture
def mock_model():
    """Mock model instance."""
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

