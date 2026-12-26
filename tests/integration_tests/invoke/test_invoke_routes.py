import asyncio
import json
import os
from datetime import datetime, timezone
from unittest.mock import patch

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from repom.database import get_reusable_sync_transaction

from fast_domain.ai.tools.task_logs import get_task_log
from fast_domain.arq.invoke_bridge import create_invoke_job_task
from fast_domain.config import config
from fast_domain.invoke import task
from fast_domain.invoke.api.routes import create_task_router
from fast_domain.invoke.execution_parameters import InvalidTaskExecutionParametersError
from fast_domain.invoke.manager import TaskLogManager
from fast_domain.invoke.metadata import TaskMetadata, TaskParameterMetadata
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.registry import TaskRegistryNotReadyError
from fast_domain.invoke.repository import TaskLogFilterParams, TaskLogRepository
from fast_domain.invoke.service import (
    SyncTaskConcurrencyLimitError,
    TaskExecutionResult,
    TaskNotApiEnabledError,
    TaskNotFoundError,
)
from tests.support.auth import install_admin_user_override
from tests.support.invoke import seed_pattern_task_logs, seed_sample_task_logs


@task(api_enabled=True)
def report_pid(c):
    print(f"pid={os.getpid()}")


@task(api_enabled=False)
def internal_report(c):
    print("internal")


@task(api_enabled=True)
def duplicate_report(c):
    print("should not run")


@task(api_enabled=True)
async def async_report_pid(c):
    print(f"pid={os.getpid()}")


@pytest.fixture
def subprocess_task_log_database(file_backed_task_log_database):
    return file_backed_task_log_database


def _build_invoke_app():
    app = FastAPI()
    app.include_router(create_task_router())
    install_admin_user_override(app)
    return app


@pytest.fixture(scope="module")
def _shared_app():
    return _build_invoke_app()


@pytest.fixture
def app(_shared_app):
    install_admin_user_override(_shared_app)
    yield _shared_app
    _shared_app.dependency_overrides.clear()


@pytest.fixture
def private_app():
    app = _build_invoke_app()
    yield app
    app.dependency_overrides.clear()


@pytest.fixture(scope="module")
def openapi_schema(_shared_app):
    return _shared_app.openapi()


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def sample_task_logs(global_db_manager, clean_task_logs):
    with global_db_manager.get_sync_transaction() as session:
        return [log.id for log in seed_sample_task_logs(session)]


@pytest.fixture
def task_log_filter_logs(global_db_manager, clean_task_logs):
    with global_db_manager.get_sync_transaction() as session:
        return seed_pattern_task_logs(session)


@pytest.fixture
def task_log_range_logs(global_db_manager, clean_task_logs):
    start = datetime(2026, 6, 24, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 6, 25, 0, 0, tzinfo=timezone.utc)
    rows = [
        (
            "range.before",
            datetime(2026, 6, 23, 23, 59, tzinfo=timezone.utc),
        ),
        ("range.today_a", datetime(2026, 6, 24, 0, 0, tzinfo=timezone.utc)),
        ("range.today_b", datetime(2026, 6, 24, 12, 0, tzinfo=timezone.utc)),
        ("range.today_c", datetime(2026, 6, 24, 23, 59, tzinfo=timezone.utc)),
        ("range.after", datetime(2026, 6, 25, 0, 0, tzinfo=timezone.utc)),
    ]

    with global_db_manager.get_sync_transaction() as session:
        for task_name, created_at in rows:
            session.add(
                TaskLog(
                    task_name=task_name,
                    status=TaskStatus.success.value,
                    error_type="",
                    message=f"{task_name} completed",
                    pid=1000,
                    created_at=created_at,
                )
            )
        session.flush()

    return {"start": start, "end": end}


def test_list_task_logs(client, sample_task_logs):
    response = client.get("/tasks/logs")

    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert "total" in data
    assert len(data["items"]) == 4
    assert data["total"] == 4


def test_list_task_logs_rejects_long_task_name(client, clean_task_logs):
    response = client.get("/tasks/logs", params={"task_name": "x" * 257})

    assert response.status_code == 422


def test_list_task_logs_with_pagination(client, sample_task_logs):
    response = client.get("/tasks/logs?skip=1&limit=2")

    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) == 2
    assert data["total"] == 4


def test_list_task_logs_filter_by_task_name(client, sample_task_logs):
    response = client.get("/tasks/logs?task_name=task_a")

    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) == 2


def test_task_log_repository_escapes_like_wildcards(global_db_manager, clean_task_logs):
    with global_db_manager.get_sync_transaction() as session:
        session.add_all(
            [
                TaskLog(
                    task_name="queue%flush",
                    status="success",
                    error_type="",
                    message="",
                    pid=1,
                ),
                TaskLog(
                    task_name="queueXflush",
                    status="success",
                    error_type="",
                    message="",
                    pid=2,
                ),
                TaskLog(
                    task_name="queue_worker",
                    status="success",
                    error_type="",
                    message="",
                    pid=3,
                ),
                TaskLog(
                    task_name="queueXworker",
                    status="success",
                    error_type="",
                    message="",
                    pid=4,
                ),
                TaskLog(
                    task_name="daily.backup",
                    status="success",
                    error_type="",
                    message="",
                    pid=5,
                ),
                TaskLog(
                    task_name="unrelated",
                    status="success",
                    error_type="",
                    message="",
                    pid=6,
                ),
            ]
        )
        session.flush()

        repo = TaskLogRepository(session)
        for query, expected_name in (
            ("%", "queue%flush"),
            ("_", "queue_worker"),
            ("backup", "daily.backup"),
        ):
            logs = repo.find(params=TaskLogFilterParams(task_name=query), limit=10)
            assert [log.task_name for log in logs] == [expected_name]


def test_list_task_logs_filter_by_status(client, sample_task_logs):
    response = client.get("/tasks/logs?status=running")

    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) == 1


def test_list_task_logs_ignores_unsupported_error_type_parameter(client, sample_task_logs):
    response = client.get("/tasks/logs?error_type=ValueError")

    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) == 4


def test_list_task_logs_can_skip_count_query(client, sample_task_logs):
    response = client.get("/tasks/logs?include_count=false")

    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) == 4
    assert data["total"] is None


def test_list_task_logs_order_by(client, sample_task_logs):
    response = client.get("/tasks/logs?order_by=id:asc")

    assert response.status_code == 200
    data = response.json()
    ids = [item["id"] for item in data["items"]]
    assert ids == sorted(ids)


def test_list_task_logs_excludes_task_name_patterns_before_pagination_and_count(
    client,
    task_log_filter_logs,
):
    response = client.get(
        "/tasks/logs",
        params={
            "exclude_task_name_patterns": "zoo-media.*",
            "offset": 1,
            "limit": 1,
            "order_by": "id:asc",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 3
    assert [item["task_name"] for item in data["items"]] == ["zoo-media"]


def test_list_task_logs_combines_exact_and_pattern_exclusions(
    client,
    task_log_filter_logs,
):
    response = client.get(
        "/tasks/logs",
        params=[
            ("exclude_task_name_patterns", "zoo-media.*"),
            ("exclude_task_names", "other.task"),
            ("order_by", "id:asc"),
        ],
    )

    assert response.status_code == 200
    data = response.json()
    assert [item["task_name"] for item in data["items"]] == [
        "prefix-zoo-media.collect",
        "zoo-media",
    ]
    assert data["total"] == 2


def test_list_task_logs_filters_created_at_range_before_pagination_and_count(
    client,
    task_log_range_logs,
):
    response = client.get(
        "/tasks/logs",
        params={
            "created_at_from": task_log_range_logs["start"].isoformat(),
            "created_at_to": task_log_range_logs["end"].isoformat(),
            "offset": 1,
            "limit": 1,
            "order_by": "id:asc",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 3
    assert [item["task_name"] for item in data["items"]] == ["range.today_b"]


def test_get_task_log(client, sample_task_logs):
    response = client.get(f"/tasks/logs/{sample_task_logs[0]}")

    assert response.status_code == 200
    data = response.json()
    assert data["item"]["id"] == sample_task_logs[0]
    assert data["item"]["task_name"] == "task_a"


def test_get_task_log_redacts_legacy_resource_claim_tokens(
    client, global_db_manager, clean_task_logs
):
    with global_db_manager.get_sync_transaction() as session:
        log = TaskLog(
            task_name="remote.resource",
            status=TaskStatus.success.value,
            error_type="",
            message="",
            option_json={
                "resource_claims": {"browser-profile": "ownership-token"}
            },
        )
        session.add(log)
        session.flush()
        log_id = log.id

    response = client.get(f"/tasks/logs/{log_id}")

    assert response.status_code == 200
    assert (
        response.json()["item"]["option_json"]["resource_claims"]
        == ["browser-profile"]
    )
    assert "ownership-token" not in response.text


def test_update_success_redacts_sensitive_result_in_api_and_mcp_raw_views(
    client,
    clean_task_logs,
    monkeypatch,
):
    monkeypatch.setattr(
        config.errorlog,
        "secret_key_pattern",
        "password|token|secret|api[_-]?key|credential",
    )
    manager = TaskLogManager(
        {
            "enable_tracking": True,
            "enable_message_logging": False,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
    )
    task_log_id = manager.create("result.redaction")
    result = {
        "token": "top-level-token-secret",
        "password": 123456,
        "credential": {"value": "custom-pattern-secret"},
        "nested": {
            "password": [{"api_key": "nested-list-secret"}],
            "status": "kept",
        },
        "records": [
            {"secret": {"value": "list-mapping-secret"}, "name": "kept"},
            {"count": 2},
        ],
        "unrelated": ["kept", {"count": 3}],
    }

    manager.update_success(task_log_id, "", result=result)

    with get_reusable_sync_transaction() as session:
        stored_option_json = session.get(TaskLog, task_log_id).option_json

    expected_result = {
        "token": "[REDACTED]",
        "password": "[REDACTED]",
        "credential": "[REDACTED]",
        "nested": {
            "password": "[REDACTED]",
            "status": "kept",
        },
        "records": [
            {"secret": "[REDACTED]", "name": "kept"},
            {"count": 2},
        ],
        "unrelated": ["kept", {"count": 3}],
    }
    assert stored_option_json["result"] == expected_result

    api_response = client.get(f"/tasks/logs/{task_log_id}")
    assert api_response.status_code == 200
    assert api_response.json()["item"]["option_json"]["result"] == expected_result

    mcp_result = get_task_log({"log_id": task_log_id, "include_raw": True})
    raw_option_json = mcp_result["raw"]["option_json"]
    assert "[REDACTED]" in raw_option_json
    secrets = (
        "top-level-token-secret",
        "custom-pattern-secret",
        "nested-list-secret",
        "list-mapping-secret",
    )
    for secret in secrets:
        assert secret not in json.dumps(stored_option_json)
        assert secret not in api_response.text
        assert secret not in raw_option_json


def test_get_task_log_not_found(client, clean_task_logs):
    response = client.get("/tasks/logs/99999")
    assert response.status_code == 404


def test_list_task_logs_empty(client, clean_task_logs):
    response = client.get("/tasks/logs")

    assert response.status_code == 200
    data = response.json()
    assert data["items"] == []
    assert "total" in data


def test_get_invoke_tasks_returns_list(client):
    with patch(
        "fast_domain.invoke.api.routes.get_api_enabled_task_payloads"
    ) as mock_list:
        mock_list.return_value = [
            TaskMetadata(
                name="backup",
                doc="Backup database.",
                track=True,
                api_enabled=True,
                parameters=[
                    TaskParameterMetadata(
                        api_name="destination",
                        cli_names=["destination", "d"],
                        kind="str",
                        required=False,
                        default="/backups",
                        help="Backup destination",
                    )
                ],
            ).to_dict()
        ]
        response = client.get("/tasks")

    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert data[0]["name"] == "backup"
    assert data[0]["doc"] == "Backup database."
    assert data[0]["track"] is True
    assert data[0]["api_enabled"] is True
    assert data[0]["parameters"] == [
        {
            "api_name": "destination",
            "cli_names": ["destination", "d"],
            "kind": "str",
            "required": False,
            "default": "/backups",
            "help": "Backup destination",
            "positional": False,
            "value_optional": False,
            "iterable": False,
            "incrementable": False,
        }
    ]
    mock_list.assert_called_once_with(include_running=True)


def test_get_invoke_tasks_can_skip_running_state(client):
    with patch(
        "fast_domain.invoke.api.routes.get_api_enabled_task_payloads"
    ) as mock_list:
        mock_list.return_value = []
        response = client.get("/tasks?include_running=false")

    assert response.status_code == 200
    mock_list.assert_called_once_with(include_running=False)


@pytest.mark.parametrize(
    ("metadata", "expected_fields"),
    [
        pytest.param(
            TaskMetadata(
                name="backup",
                doc="Backup database.",
                track=True,
                api_enabled=True,
            ).to_dict(),
            {"parameters": []},
            id="parameterless-task",
        ),
        pytest.param(
            TaskMetadata(
                name="backup",
                api_enabled=True,
                arq_cron={
                    "hour": 3,
                    "minute": 0,
                    "parameters": {"retention_days": 30},
                },
            ).to_dict(),
            {
                "arq_cron": {
                    "hour": 3,
                    "minute": 0,
                    "parameters": {"retention_days": 30},
                },
                "arq_random": None,
            },
            id="cron-schedule",
        ),
        pytest.param(
            TaskMetadata(
                name="crawl-feed",
                api_enabled=True,
                arq_random={"runs": 5, "window": "1d"},
            ).to_dict(),
            {"arq_cron": None, "arq_random": {"runs": 5, "window": "1d"}},
            id="random-schedule",
        ),
        pytest.param(
            TaskMetadata(
                name="backup",
                api_enabled=True,
                expected_outcome={"max_duration_sec": 900},
            ).to_dict(),
            {"expected_outcome": {"max_duration_sec": 900}},
            id="expected-outcome",
        ),
    ],
)
def test_get_invoke_tasks_returns_metadata_payload(client, metadata, expected_fields):
    with patch(
        "fast_domain.invoke.api.routes.get_api_enabled_task_payloads",
        return_value=[metadata],
    ) as mock_list:
        response = client.get("/tasks")

    assert response.status_code == 200
    payload = response.json()[0]
    for field, expected in expected_fields.items():
        assert payload[field] == expected
    mock_list.assert_called_once_with(include_running=True)


@pytest.mark.parametrize(
    (
        "exception",
        "task_name",
        "request_body",
        "expected_status",
        "expected_detail",
        "exception_message_is_hidden",
    ),
    [
        pytest.param(
            TaskNotFoundError("Task 'nonexistent' not found"),
            "nonexistent",
            {"parameters": {}},
            404,
            "Task 'nonexistent' not found",
            False,
            id="task-not-found",
        ),
        pytest.param(
            TaskNotApiEnabledError("Task 'disabled-task' is not API-enabled"),
            "disabled-task",
            {"parameters": {}},
            403,
            "Task 'disabled-task' is not API-enabled",
            False,
            id="api-disabled",
        ),
        pytest.param(
            TaskRegistryNotReadyError("Task registry has not been built yet"),
            "backup",
            {"parameters": {}},
            503,
            "Task registry has not been built yet",
            False,
            id="registry-not-ready",
        ),
        pytest.param(
            InvalidTaskExecutionParametersError(
                "Unknown task execution parameter(s): extra. Allowed parameter(s): destination.",
                unknown_parameters=["extra"],
                allowed_parameters=["destination"],
            ),
            "backup",
            {"parameters": {"extra": True}},
            422,
            "Unknown task execution parameter(s): extra",
            False,
            id="unknown-parameter",
        ),
        pytest.param(
            InvalidTaskExecutionParametersError(
                "Invalid task execution parameter value(s): retries must be int, got str."
            ),
            "backup",
            {"parameters": {"retries": "2"}},
            422,
            "retries must be int, got str",
            False,
            id="parameter-type-mismatch",
        ),
        pytest.param(
            None,
            "backup",
            {"parameters": ["destination"]},
            422,
            None,
            False,
            id="parameters-must-be-object",
        ),
        pytest.param(
            RuntimeError("Database connection failed"),
            "backup",
            {"parameters": {}},
            500,
            "Task execution failed",
            True,
            id="unexpected-execution-error",
        ),
    ],
)
def test_post_invoke_tasks_run_maps_errors_to_http_status(
    client,
    exception,
    task_name,
    request_body,
    expected_status,
    expected_detail,
    exception_message_is_hidden,
):
    if exception is None:
        response = client.post(f"/tasks/{task_name}/run", json=request_body)
    else:
        with patch(
            "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess",
            side_effect=exception,
        ) as mock_execute:
            response = client.post(f"/tasks/{task_name}/run", json=request_body)
            mock_execute.assert_called_once()

    assert response.status_code == expected_status
    if expected_detail is not None:
        assert expected_detail in response.json()["detail"]
    if exception_message_is_hidden:
        assert str(exception) not in response.text


def test_get_invoke_tasks_returns_503_when_registry_not_ready(client):
    with patch(
        "fast_domain.invoke.api.routes.get_api_enabled_task_payloads"
    ) as mock_list:
        mock_list.side_effect = TaskRegistryNotReadyError("Task registry has not been built yet")
        response = client.get("/tasks")

    assert response.status_code == 503


def test_list_task_health_returns_rollups(client):
    with patch(
        "fast_domain.invoke.api.routes.get_task_health_payload"
    ) as mock_health:
        mock_health.return_value = {
            "total": 1,
            "items": [
                {
                    "name": "backup",
                    "api_enabled": False,
                    "doc": "Backup database.",
                    "short_description": "Backup database.",
                    "arq_cron": {"hour": 3},
                    "arq_random": None,
                    "expected_outcome": {"max_duration_sec": 900},
                    "last_status": "success",
                    "last_run_at": "2026-07-01T09:00:00Z",
                    "last_duration_sec": 12.0,
                    "last_log_id": 123,
                    "runs": 3,
                    "successes": 3,
                    "errors": 0,
                    "error_rate": 0.0,
                    "last_error_type": None,
                    "avg_duration_sec": 10.0,
                    "max_duration_sec": 12.0,
                    "timeout_budget_sec": 900.0,
                    "near_timeout": False,
                    "has_anomaly": False,
                    "reason": "",
                    "worst_log_id": None,
                }
            ],
        }
        response = client.get(
            "/tasks/health?task_name=back&only_anomalies=true&window_hours=6&window_count=20"
        )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["name"] == "backup"
    assert data["items"][0]["api_enabled"] is False
    mock_health.assert_called_once_with(
        task_name="back",
        only_anomalies=True,
        window_hours=6.0,
        window_count=20,
    )


def test_list_task_health_builds_registry_when_not_ready(client):
    with (
        patch(
            "fast_domain.invoke.health.get_task_registry",
            side_effect=TaskRegistryNotReadyError(
                "Task registry has not been built yet"
            ),
        ),
        patch("fast_domain.invoke.health.refresh_task_registry") as mock_refresh,
    ):
        mock_refresh.return_value.health_metadata_payload = []
        mock_refresh.return_value.tasks_by_name = {}
        response = client.get("/tasks/health")

    assert response.status_code == 200
    assert response.json()["items"] == []
    mock_refresh.assert_called_once_with()


def test_list_task_logs_has_error_field(client, sample_task_logs):
    response = client.get("/tasks/logs")

    assert response.status_code == 200
    data = response.json()
    for item in data["items"]:
        assert "has_error" in item
        assert item["has_error"] is (
            item["status"] == TaskStatus.error.value or bool(item["error_type"])
        )


def test_list_task_logs_error_only_includes_status_error_without_type(
    client,
    global_db_manager,
    clean_task_logs,
):
    with global_db_manager.get_sync_transaction() as session:
        status_only = TaskLog(
            task_name="status_only_error",
            status=TaskStatus.error.value,
            error_type="",
            message="",
            pid=1000,
        )
        success = TaskLog(
            task_name="status_only_error",
            status=TaskStatus.success.value,
            error_type="",
            message="",
            pid=1000,
        )
        session.add_all([status_only, success])
        session.flush()
        status_only_id = status_only.id

    response = client.get(
        "/tasks/logs",
        params={"task_name": "status_only_error", "error_only": "true"},
    )

    assert response.status_code == 200
    data = response.json()
    assert [item["id"] for item in data["items"]] == [status_only_id]
    assert data["items"][0]["has_error"] is True


def test_router_prefix(app):
    routes = [route.path for route in app.routes]
    assert "/tasks/health" in routes
    assert "/tasks/logs" in routes
    assert "/tasks/logs/{log_id}" in routes


def test_openapi_groups_task_endpoints_under_tasks_tag(openapi_schema):
    schema = openapi_schema
    paths = schema["paths"]
    task_operations = [
        paths["/tasks"]["get"],
        paths["/tasks/health"]["get"],
        paths["/tasks/{task_name}/run"]["post"],
        paths["/tasks/logs"]["get"],
        paths["/tasks/logs/{log_id}"]["get"],
    ]

    assert all(operation["tags"] == ["Tasks"] for operation in task_operations)


def test_openapi_exposes_task_logs_order_by_enum(openapi_schema):
    schema = openapi_schema
    parameters = schema["paths"]["/tasks/logs"]["get"]["parameters"]
    order_by_param = next(param for param in parameters if param["name"] == "order_by")

    assert order_by_param["schema"]["anyOf"][0]["$ref"] == "#/components/schemas/TaskLogRepositoryOrderBy"
    assert order_by_param["schema"]["anyOf"][1]["type"] == "null"
    assert order_by_param["schema"]["default"] == "id:desc"
    assert schema["components"]["schemas"]["TaskLogRepositoryOrderBy"]["enum"] == [
        "id:asc",
        "id:desc",
        "created_at:asc",
        "created_at:desc",
        "started_at:asc",
        "started_at:desc",
        "finished_at:asc",
        "finished_at:desc",
    ]


def test_openapi_exposes_task_log_pattern_exclusion_query(openapi_schema):
    schema = openapi_schema
    parameters = schema["paths"]["/tasks/logs"]["get"]["parameters"]
    pattern_param = next(
        param for param in parameters if param["name"] == "exclude_task_name_patterns"
    )

    array_schema = pattern_param["schema"]["anyOf"][0]
    assert pattern_param["in"] == "query"
    assert array_schema["type"] == "array"
    assert array_schema["items"]["type"] == "string"
    assert pattern_param["schema"]["default"] == []


def test_openapi_exposes_task_log_created_at_range_queries(openapi_schema):
    schema = openapi_schema
    parameters = schema["paths"]["/tasks/logs"]["get"]["parameters"]

    for name in ("created_at_from", "created_at_to"):
        param = next(param for param in parameters if param["name"] == name)
        param_schema = param["schema"]
        date_time_schema = next(
            item for item in param_schema["anyOf"] if item.get("type") == "string"
        )

        assert param["in"] == "query"
        assert date_time_schema["format"] == "date-time"
        assert any(item.get("type") == "null" for item in param_schema["anyOf"])


def test_openapi_exposes_task_metadata_schedule_fields(openapi_schema):
    schema = openapi_schema
    properties = schema["components"]["schemas"]["TaskMetadataResponse"]["properties"]

    for field_name in ("arq_cron", "arq_random"):
        field_schema = properties[field_name]
        assert any(item.get("type") == "object" for item in field_schema["anyOf"])
        assert any(item.get("type") == "null" for item in field_schema["anyOf"])


def test_openapi_exposes_task_metadata_expected_outcome_field(openapi_schema):
    schema = openapi_schema
    properties = schema["components"]["schemas"]["TaskMetadataResponse"]["properties"]
    field_schema = properties["expected_outcome"]
    assert any(item.get("type") == "object" for item in field_schema["anyOf"])
    assert any(item.get("type") == "null" for item in field_schema["anyOf"])


def test_openapi_exposes_task_health_endpoint(openapi_schema):
    schema = openapi_schema
    assert "/tasks/health" in schema["paths"]
    response_schema = schema["paths"]["/tasks/health"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]
    assert response_schema["$ref"] == "#/components/schemas/GenericListResponse_TaskHealthResponse_"
    health_properties = schema["components"]["schemas"]["TaskHealthResponse"]["properties"]
    assert health_properties["api_enabled"]["type"] == "boolean"


def test_openapi_exposes_task_parameter_metadata_fields(openapi_schema):
    schema = openapi_schema
    metadata_properties = schema["components"]["schemas"]["TaskMetadataResponse"]["properties"]
    parameters_schema = metadata_properties["parameters"]
    assert parameters_schema["type"] == "array"
    assert parameters_schema["items"]["$ref"] == (
        "#/components/schemas/TaskParameterMetadataResponse"
    )

    parameter_properties = schema["components"]["schemas"][
        "TaskParameterMetadataResponse"
    ]["properties"]
    assert set(parameter_properties) >= {
        "api_name",
        "cli_names",
        "kind",
        "required",
        "default",
        "help",
        "positional",
        "value_optional",
        "iterable",
        "incrementable",
    }


def test_post_invoke_tasks_run_success(client):
    with patch(
        "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess"
    ) as mock_execute:
        mock_execute.return_value = TaskExecutionResult(
            status="success",
            stdout="Task executed successfully",
            stderr="",
            error_type="",
            error_message="",
            task_log_id=42,
        )

        response = client.post("/tasks/backup/run", json={"parameters": {}})

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["stdout"] == "Task executed successfully"
    assert data["task_log_id"] == 42


def test_post_invoke_tasks_run_async_falls_back_to_sync_when_arq_disabled(client):
    with (
        patch(
            "fast_domain.invoke.api.routes._is_arq_available",
            return_value=False,
        ),
        patch(
            "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess"
        ) as mock_execute,
    ):
        mock_execute.return_value = TaskExecutionResult(
            status="success",
            stdout="Task executed without arq",
            stderr="",
            error_type="",
            error_message="",
            task_log_id=42,
        )

        response = client.post("/tasks/backup/run?mode=async", json={"parameters": {}})

    assert response.status_code == 200
    assert response.json() == {
        "status": "success",
        "stdout": "Task executed without arq",
        "stderr": "",
        "error_type": "",
        "error_message": "",
        "task_log_id": 42,
    }
    assert "arq_job_id" not in response.json()
    mock_execute.assert_called_once_with("backup")


def test_post_invoke_tasks_run_sync_returns_gateway_timeout(client):
    with patch(
        "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess",
        side_effect=asyncio.TimeoutError,
    ):
        response = client.post(
            "/tasks/backup/run?mode=sync",
            json={"parameters": {}},
        )

    assert response.status_code == 504
    assert "timed out" in response.json()["detail"]


def test_post_invoke_tasks_run_sync_rejects_exhausted_concurrency_quota(client):
    with patch(
        "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess",
        side_effect=SyncTaskConcurrencyLimitError("quota exhausted"),
    ):
        response = client.post(
            "/tasks/backup/run?mode=sync",
            json={"parameters": {}},
        )

    assert response.status_code == 429
    assert response.json()["detail"] == "quota exhausted"


async def test_post_invoke_tasks_run_sync_does_not_block_concurrent_requests(
    private_app,
):
    @private_app.get("/ping")
    async def ping():
        return {"ok": True}

    slow_task_started = asyncio.Event()
    release_slow_task = asyncio.Event()

    async def slow_execute(task_name: str):
        assert task_name == "backup"
        slow_task_started.set()
        await release_slow_task.wait()
        return TaskExecutionResult(
            status="success",
            stdout="slow task complete",
            stderr="",
            error_type="",
            error_message="",
            task_log_id=None,
        )

    transport = httpx.ASGITransport(app=private_app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as async_client:
        with (
            patch(
                "fast_domain.invoke.api.routes._is_arq_available",
                return_value=False,
            ),
            patch(
                "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess",
                side_effect=slow_execute,
            ),
        ):
            slow_request = asyncio.create_task(
                async_client.post(
                    "/tasks/backup/run?mode=sync", json={"parameters": {}}
                )
            )
            await slow_task_started.wait()
            try:
                ping_response = await asyncio.wait_for(
                    async_client.get("/ping"), timeout=1
                )
                assert not slow_request.done()
            finally:
                release_slow_task.set()
            slow_response = await slow_request

    assert ping_response.status_code == 200
    assert ping_response.json() == {"ok": True}
    assert slow_response.status_code == 200
    assert slow_response.json()["status"] == "success"


def test_post_invoke_tasks_run_sync_executes_task_body_in_child_process(
    client, subprocess_task_log_database
):
    with patch(
        "fast_domain.invoke.service.get_task_by_name",
        return_value=report_pid,
    ):
        response = client.post(
            "/tasks/ops.report-pid/run?mode=sync",
            json={"parameters": {}},
        )

    assert response.status_code == 200
    data = response.json()
    child_pid = int(data["stdout"].strip().removeprefix("pid="))
    assert data["status"] == "success"
    assert child_pid != os.getpid()


def test_post_invoke_tasks_run_sync_executes_async_task_body_in_child_process(
    client, subprocess_task_log_database
):
    with patch(
        "fast_domain.invoke.service.get_task_by_name",
        return_value=async_report_pid,
    ):
        response = client.post(
            "/tasks/ops.async-report-pid/run?mode=sync",
            json={"parameters": {}},
        )

    assert response.status_code == 200
    data = response.json()
    child_pid = int(data["stdout"].strip().removeprefix("pid="))
    assert data["status"] == "success"
    assert child_pid != os.getpid()


async def test_arq_invoke_job_executes_async_task_body(
    clean_task_logs,
    monkeypatch,
    threaded_run_inline,
):

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        threaded_run_inline,
    )

    runner = create_invoke_job_task("ops.async-report-pid", async_report_pid)

    result = await runner({}, task_log_id=123)

    assert result["status"] == "success"
    assert int(result["stdout"].strip().removeprefix("pid=")) == os.getpid()


def test_post_invoke_tasks_run_sync_api_disabled_uses_real_executor(client):
    with patch(
        "fast_domain.invoke.service.get_task_by_name",
        return_value=internal_report,
    ):
        response = client.post(
            "/tasks/ops.internal-report/run?mode=sync",
            json={"parameters": {}},
        )

    assert response.status_code == 403
    assert response.json()["detail"] == "Task 'ops.internal-report' is not API-enabled"


def test_post_invoke_tasks_run_sync_duplicate_uses_real_subprocess(
    client,
    global_db_manager,
    subprocess_task_log_database,
):
    with global_db_manager.get_sync_transaction() as session:
        session.add(
            TaskLog(
                task_name="ops.duplicate-report",
                status=TaskStatus.running.value,
                error_type="",
                message="already running",
                pid=os.getpid(),
            )
        )
        session.flush()

    with patch(
        "fast_domain.invoke.service.get_task_by_name",
        return_value=duplicate_report,
    ):
        response = client.post(
            "/tasks/ops.duplicate-report/run?mode=sync",
            json={"parameters": {}},
        )

    assert response.status_code == 409
    assert "Task 'ops.duplicate-report' is already running" in response.json()["detail"]


def test_post_invoke_tasks_run_with_parameters(client):
    with patch(
        "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess"
    ) as mock_execute:
        mock_execute.return_value = TaskExecutionResult(
            status="success",
            stdout="Backup type: full, destination: /backups",
            stderr="",
            task_log_id=None,
        )

        response = client.post(
            "/tasks/backup/run",
            json={"parameters": {"backup_type": "full", "destination": "/backups"}},
        )

    assert response.status_code == 200
    call_args = mock_execute.call_args
    assert call_args[0][0] == "backup"
    assert call_args[1]["backup_type"] == "full"
    assert call_args[1]["destination"] == "/backups"


def test_post_invoke_tasks_run_async_forwards_parameters(client):
    with patch("fast_domain.invoke.api.routes._is_arq_available", return_value=True), patch(
        "fast_domain.invoke.api.routes.enqueue_invoke_task"
    ) as mock_enqueue:
        mock_enqueue.return_value = {
            "status": "queued",
            "task_log_id": 456,
            "arq_job_id": "job-456",
        }

        response = client.post(
            "/tasks/backup/run?mode=async",
            json={"parameters": {"backup_type": "full", "destination": "/backups"}},
        )

    assert response.status_code == 200
    assert response.json() == {
        "status": "queued",
        "task_log_id": 456,
        "arq_job_id": "job-456",
    }
    call_args = mock_enqueue.call_args
    assert call_args[0][0] == "backup"
    assert call_args[1]["backup_type"] == "full"
    assert call_args[1]["destination"] == "/backups"
