from unittest.mock import Mock, patch

import pytest
from fastapi import FastAPI
from invoke import Collection
from invoke import task as invoke_task

from fast_domain.invoke.registry import (
    CachedTaskMetadata,
    TaskRegistryNotReadyError,
    clear_task_registry,
    get_task_registry,
    refresh_task_registry,
    task_registry_lifespan,
)


class TestTaskRegistry:
    def setup_method(self):
        clear_task_registry()

    def teardown_method(self):
        clear_task_registry()

    def test_get_task_registry_raises_when_not_ready(self):
        with pytest.raises(TaskRegistryNotReadyError):
            get_task_registry()

    def test_refresh_task_registry_builds_snapshot(self):
        @invoke_task
        def backup(c):
            """Backup database."""

        backup.api_enabled = True
        backup.should_track = True

        collection = Collection()
        collection.add_task(backup, name="backup")

        with patch(
            "fast_domain.invoke.loader.load_task_collection_from_config",
            return_value=collection,
        ):
            snapshot = refresh_task_registry()

        assert "backup" in snapshot.tasks_by_name
        assert snapshot.api_metadata == [
            CachedTaskMetadata(
                name="backup",
                doc="Backup database.",
                track=True,
                api_enabled=True,
            )
        ]
        assert get_task_registry() is snapshot

    @pytest.mark.asyncio
    async def test_task_registry_lifespan_builds_on_startup(self):
        snapshot = Mock()
        app = FastAPI()

        with patch(
            "fast_domain.invoke.registry.refresh_task_registry",
            return_value=snapshot,
        ) as mock_refresh:
            async with task_registry_lifespan(app):
                pass

        mock_refresh.assert_called_once_with()
