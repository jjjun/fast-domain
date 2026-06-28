from unittest.mock import Mock, patch

import pytest
from fastapi import FastAPI
from invoke import Collection
from invoke import task as invoke_task

from fast_domain.invoke.registry import (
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
        assert snapshot.api_metadata_payload == [
            {
                "name": "backup",
                "doc": "Backup database.",
                "track": True,
                "api_enabled": True,
                "is_running": False,
                "parameters": [],
            }
        ]
        assert get_task_registry() is snapshot

    def test_registry_extracts_required_parameter_metadata(self):
        @invoke_task
        def backup(c, destination):
            pass

        backup.api_enabled = True
        backup.should_track = False

        collection = Collection()
        collection.add_task(backup, name="backup")

        with patch(
            "fast_domain.invoke.loader.load_task_collection_from_config",
            return_value=collection,
        ):
            snapshot = refresh_task_registry()

        assert snapshot.api_metadata_payload[0]["parameters"] == [
            {
                "api_name": "destination",
                "cli_names": ["destination", "d"],
                "kind": "str",
                "required": True,
                "default": None,
                "help": None,
                "positional": True,
                "value_optional": False,
                "iterable": False,
                "incrementable": False,
            }
        ]

    def test_registry_extracts_defaulted_underscore_parameter_metadata(self):
        @invoke_task(help={"display_name": "Optional display name"})
        def create_admin(c, display_name=None):
            pass

        create_admin.api_enabled = True
        create_admin.should_track = False

        collection = Collection()
        collection.add_task(create_admin, name="create-admin")

        with patch(
            "fast_domain.invoke.loader.load_task_collection_from_config",
            return_value=collection,
        ):
            snapshot = refresh_task_registry()

        assert snapshot.api_metadata_payload[0]["parameters"] == [
            {
                "api_name": "display_name",
                "cli_names": ["display-name", "d"],
                "kind": "str",
                "required": False,
                "default": None,
                "help": "Optional display name",
                "positional": False,
                "value_optional": False,
                "iterable": False,
                "incrementable": False,
            }
        ]

    def test_registry_extracts_display_kinds_and_invoke_flags(self):
        @invoke_task(
            positional=["source"],
            optional=["maybe"],
            iterable=["tags"],
            incrementable=["verbose"],
        )
        def sample(
            c,
            source,
            enabled=False,
            count=1,
            label="default",
            tags=(),
            verbose=0,
            maybe="fallback",
        ):
            pass

        sample.api_enabled = True
        sample.should_track = False

        collection = Collection()
        collection.add_task(sample, name="sample")

        with patch(
            "fast_domain.invoke.loader.load_task_collection_from_config",
            return_value=collection,
        ):
            snapshot = refresh_task_registry()

        parameters = {
            param["api_name"]: param
            for param in snapshot.api_metadata_payload[0]["parameters"]
        }
        assert parameters["source"]["kind"] == "str"
        assert parameters["source"]["required"] is True
        assert parameters["source"]["positional"] is True
        assert parameters["enabled"]["kind"] == "bool"
        assert parameters["enabled"]["default"] is False
        assert parameters["count"]["kind"] == "int"
        assert parameters["count"]["default"] == 1
        assert parameters["label"]["kind"] == "str"
        assert parameters["label"]["default"] == "default"
        assert parameters["tags"]["kind"] == "list"
        assert parameters["tags"]["default"] == []
        assert parameters["tags"]["iterable"] is True
        assert parameters["verbose"]["incrementable"] is True
        assert parameters["maybe"]["value_optional"] is True

    def test_registry_uses_null_for_non_json_safe_defaults(self):
        default_value = object()

        @invoke_task
        def sample(c, token=default_value):
            pass

        sample.api_enabled = True
        sample.should_track = False

        collection = Collection()
        collection.add_task(sample, name="sample")

        with patch(
            "fast_domain.invoke.loader.load_task_collection_from_config",
            return_value=collection,
        ):
            snapshot = refresh_task_registry()

        parameter = snapshot.api_metadata_payload[0]["parameters"][0]
        assert parameter["required"] is False
        assert parameter["default"] is None

    def test_registry_warns_for_duplicate_task_exports(self, caplog):
        @invoke_task
        def cleanup(c):
            pass

        cleanup.api_enabled = True

        collection = Collection()
        collection.add_task(cleanup, name="cleanup")
        ops_collection = Collection()
        ops_collection.add_task(cleanup, name="cleanup-alias")
        collection.add_collection(ops_collection, name="ops")

        caplog.set_level("WARNING", logger="fast_domain")
        with patch(
            "fast_domain.invoke.loader.load_task_collection_from_config",
            return_value=collection,
        ):
            snapshot = refresh_task_registry()

        assert snapshot.tasks_by_name["cleanup"] is cleanup
        assert snapshot.tasks_by_name["ops.cleanup-alias"] is cleanup
        assert [metadata["name"] for metadata in snapshot.api_metadata_payload] == [
            "cleanup",
            "ops.cleanup-alias",
        ]

        duplicate_warnings = [
            record
            for record in caplog.records
            if "Duplicate invoke task export detected" in record.message
        ]
        assert len(duplicate_warnings) == 1
        warning_message = duplicate_warnings[0].message
        assert "cleanup" in warning_message
        assert "ops.cleanup-alias" in warning_message
        assert "__fast_domain_skip_task_collection__" in warning_message

    def test_registry_does_not_warn_for_distinct_tasks_with_same_function_name(
        self,
        caplog,
    ):
        def cleanup(c):
            pass

        first_cleanup = invoke_task(cleanup)
        second_cleanup = invoke_task(cleanup)

        collection = Collection()
        collection.add_task(first_cleanup, name="cleanup")
        ops_collection = Collection()
        ops_collection.add_task(second_cleanup, name="cleanup")
        collection.add_collection(ops_collection, name="ops")

        caplog.set_level("WARNING", logger="fast_domain")
        with patch(
            "fast_domain.invoke.loader.load_task_collection_from_config",
            return_value=collection,
        ):
            snapshot = refresh_task_registry()

        assert snapshot.tasks_by_name["cleanup"] is first_cleanup
        assert snapshot.tasks_by_name["ops.cleanup"] is second_cleanup
        assert not any(
            "Duplicate invoke task export detected" in record.message
            for record in caplog.records
        )

    def test_registry_parameter_extraction_does_not_mutate_task_help(self):
        help_value = {"display_name": "Optional display name"}

        @invoke_task(help=help_value)
        def create_admin(c, display_name=None):
            pass

        create_admin.api_enabled = True
        create_admin.should_track = False
        original_help = create_admin.help

        collection = Collection()
        collection.add_task(create_admin, name="create-admin")

        with patch(
            "fast_domain.invoke.loader.load_task_collection_from_config",
            return_value=collection,
        ):
            refresh_task_registry()

        assert create_admin.help is original_help
        assert create_admin.help == {"display_name": "Optional display name"}

    def test_registry_handles_task_level_string_help_when_extracting_parameters(self):
        @invoke_task
        def sample(c, value=1):
            pass

        sample.help = "Task level help"
        sample.api_enabled = True
        sample.should_track = False

        collection = Collection()
        collection.add_task(sample, name="sample")

        with patch(
            "fast_domain.invoke.loader.load_task_collection_from_config",
            return_value=collection,
        ):
            snapshot = refresh_task_registry()

        assert sample.help == "Task level help"
        assert snapshot.api_metadata_payload[0]["parameters"] == [
            {
                "api_name": "value",
                "cli_names": ["value", "v"],
                "kind": "int",
                "required": False,
                "default": 1,
                "help": None,
                "positional": False,
                "value_optional": False,
                "iterable": False,
                "incrementable": False,
            }
        ]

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
