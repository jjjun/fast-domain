import asyncio
import os
import time
from datetime import datetime, timezone
from unittest.mock import patch

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from repom.database import _db_manager

from fast_domain.arq.invoke_bridge import create_invoke_job_task
from fast_domain.auth.dependencies import get_current_active_user
from fast_domain.auth.models import User
from fast_domain.invoke import task
from fast_domain.invoke.api.routes import create_task_router
from fast_domain.invoke.execution_parameters import InvalidTaskExecutionParametersError
from fast_domain.invoke.metadata import TaskMetadata, TaskParameterMetadata
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.registry import TaskRegistryNotReadyError
from fast_domain.invoke.repository import TaskLogFilterParams, TaskLogRepository
from fast_domain.invoke.service import (
    SyncTaskConcurrencyLimitError,
    TaskExecutionResult,
    TaskNotApiEnabledError,
    TaskNotFoundError,
    execute_task_object,
)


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
def db_manager():
    return _db_manager


@pytest.fixture
def setup_task_logs_table(db_manager):
    with db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)
        TaskLog.__table__.create(bind=session.bind, checkfirst=True)
    yield
    with db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)


@pytest.fixture
def subprocess_task_log_database(db_manager, monkeypatch, tmp_path):
    from repom.config import config as repom_config

    db_file = "invoke_subprocess.sqlite3"
    original_sqlite = {
        "db_path": repom_config.sqlite.db_path,
        "db_file": repom_config.sqlite.db_file,
        "use_in_memory_for_tests": repom_config.sqlite.use_in_memory_for_tests,
    }
    monkeypatch.setenv("CONFIG_HOOK", "fast_domain.config_hook:hook_config")
    monkeypatch.setenv("SQLITE_USE_FILE_DB", "1")
    monkeypatch.setenv("SQLITE_DB_PATH", str(tmp_path))
    monkeypatch.setenv("SQLITE_DB_FILE", db_file)

    db_manager.dispose_sync()
    repom_config.sqlite.db_path = str(tmp_path)
    repom_config.sqlite.db_file = db_file
    repom_config.sqlite.use_in_memory_for_tests = False

    try:
        with db_manager.get_sync_transaction() as session:
            TaskLog.__table__.create(bind=session.bind, checkfirst=True)
        yield
    finally:
        db_manager.dispose_sync()
        repom_config.sqlite.db_path = original_sqlite["db_path"]
        repom_config.sqlite.db_file = original_sqlite["db_file"]
        repom_config.sqlite.use_in_memory_for_tests = original_sqlite[
            "use_in_memory_for_tests"
        ]


@pytest.fixture
def app():
    app = FastAPI()
    app.include_router(create_task_router())

    async def override_get_current_active_user():
        return User(
            id=1,
            email="admin@example.com",
            hashed_password="hashed",
            role="admin",
            tenant="default",
            display_name="Admin User",
            is_active=True,
            is_verified=True,
            is_superuser=False,
        )

    app.dependency_overrides[get_current_active_user] = override_get_current_active_user
    return app


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def sample_task_logs(db_manager, setup_task_logs_table):
    logs_data = [
        {"task_name": "task_a", "status": TaskStatus.success.value, "error_type": "", "message": "task_a completed", "pid": 1000},
        {"task_name": "task_a", "status": TaskStatus.error.value, "error_type": "ValueError", "message": "task_a failed", "pid": 1001},
        {"task_name": "task_b", "status": TaskStatus.running.value, "error_type": "", "message": "task_b in progress", "pid": os.getpid()},
        {"task_name": "task_c", "status": TaskStatus.error.value, "error_type": "RuntimeError", "message": "task_c crashed", "pid": 1003},
    ]

    log_ids = []
    with db_manager.get_sync_transaction() as session:
        for log_data in logs_data:
            log = TaskLog(**log_data)
            session.add(log)
            session.flush()
            log_ids.append(log.id)

    return log_ids


@pytest.fixture
def task_log_filter_logs(db_manager, setup_task_logs_table):
    names = [
        "zoo-media.collect",
        "prefix-zoo-media.collect",
        "zoo-media.transcript",
        "zoo-media",
        "other.task",
    ]

    with db_manager.get_sync_transaction() as session:
        for name in names:
            session.add(
                TaskLog(
                    task_name=name,
                    status=TaskStatus.success.value,
                    error_type="",
                    message=f"{name} completed",
                    pid=1000,
                )
            )
        session.flush()

    return names


@pytest.fixture
def task_log_range_logs(db_manager, setup_task_logs_table):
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

    with db_manager.get_sync_transaction() as session:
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


def test_list_task_logs_rejects_long_task_name(client, setup_task_logs_table):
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
    assert len(data["items"]) >= 2


def test_task_log_repository_escapes_like_wildcards(db_manager, setup_task_logs_table):
    with db_manager.get_sync_transaction() as session:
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
    assert len(data["items"]) >= 1


def test_list_task_logs_filter_by_error_type(client, sample_task_logs):
    response = client.get("/tasks/logs?error_type=ValueError")

    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) >= 1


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


def test_get_task_log_not_found(client, setup_task_logs_table):
    response = client.get("/tasks/logs/99999")
    assert response.status_code == 404


def test_list_task_logs_empty(client, setup_task_logs_table):
    response = client.get("/tasks/logs")

    assert response.status_code == 200
    data = response.json()
    assert data["items"] == []
    assert "count" in data or "total" in data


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


def test_get_invoke_tasks_api_enabled_only(client):
    with patch(
        "fast_domain.invoke.api.routes.get_api_enabled_task_payloads"
    ) as mock_list:
        mock_list.return_value = [
            TaskMetadata(name="backup", api_enabled=True).to_dict(),
            TaskMetadata(name="cleanup", api_enabled=True).to_dict(),
        ]
        response = client.get("/tasks")

    assert response.status_code == 200
    data = response.json()
    assert all(task["api_enabled"] is True for task in data)


def test_get_invoke_tasks_has_metadata_fields(client):
    with patch(
        "fast_domain.invoke.api.routes.get_api_enabled_task_payloads"
    ) as mock_list:
        mock_list.return_value = [
            TaskMetadata(
                name="backup",
                doc="Backup database.",
                track=True,
                api_enabled=True,
            ).to_dict()
        ]
        response = client.get("/tasks")

    assert response.status_code == 200
    first_task = response.json()[0]
    assert "name" in first_task
    assert "track" in first_task
    assert "api_enabled" in first_task
    assert "parameters" in first_task


def test_get_invoke_tasks_returns_empty_parameters_for_parameterless_task(client):
    with patch(
        "fast_domain.invoke.api.routes.get_api_enabled_task_payloads"
    ) as mock_list:
        mock_list.return_value = [
            TaskMetadata(
                name="backup",
                doc="Backup database.",
                track=True,
                api_enabled=True,
            ).to_dict()
        ]
        response = client.get("/tasks")

    assert response.status_code == 200
    assert response.json()[0]["parameters"] == []


def test_get_invoke_tasks_returns_arq_cron_schedule(client):
    with patch(
        "fast_domain.invoke.api.routes.get_api_enabled_task_payloads"
    ) as mock_list:
        mock_list.return_value = [
            TaskMetadata(
                name="backup",
                api_enabled=True,
                arq_cron={
                    "hour": 3,
                    "minute": 0,
                    "parameters": {"retention_days": 30},
                },
            ).to_dict()
        ]
        response = client.get("/tasks")

    assert response.status_code == 200
    data = response.json()
    assert data[0]["arq_cron"] == {
        "hour": 3,
        "minute": 0,
        "parameters": {"retention_days": 30},
    }
    assert data[0]["arq_random"] is None


def test_get_invoke_tasks_returns_arq_random_schedule(client):
    with patch(
        "fast_domain.invoke.api.routes.get_api_enabled_task_payloads"
    ) as mock_list:
        mock_list.return_value = [
            TaskMetadata(
                name="crawl-feed",
                api_enabled=True,
                arq_random={"runs": 5, "window": "1d"},
            ).to_dict()
        ]
        response = client.get("/tasks")

    assert response.status_code == 200
    data = response.json()
    assert data[0]["arq_cron"] is None
    assert data[0]["arq_random"] == {"runs": 5, "window": "1d"}


def test_get_invoke_tasks_returns_null_schedule_fields_when_unscheduled(client):
    with patch(
        "fast_domain.invoke.api.routes.get_api_enabled_task_payloads"
    ) as mock_list:
        mock_list.return_value = [
            TaskMetadata(
                name="backup",
                api_enabled=True,
            ).to_dict()
        ]
        response = client.get("/tasks")

    assert response.status_code == 200
    data = response.json()
    assert data[0]["arq_cron"] is None
    assert data[0]["arq_random"] is None


def test_get_invoke_tasks_returns_expected_outcome_metadata(client):
    with patch(
        "fast_domain.invoke.api.routes.get_api_enabled_task_payloads"
    ) as mock_list:
        mock_list.return_value = [
            TaskMetadata(
                name="backup",
                api_enabled=True,
                expected_outcome={"max_duration_sec": 900},
            ).to_dict()
        ]
        response = client.get("/tasks")

    assert response.status_code == 200
    assert response.json()[0]["expected_outcome"] == {"max_duration_sec": 900}


def test_get_invoke_tasks_handles_registry_metadata(client):
    with patch(
        "fast_domain.invoke.api.routes.get_api_enabled_task_payloads"
    ) as mock_list:
        mock_list.return_value = [
            TaskMetadata(
                name="create-domain",
                doc="Create a domain.",
                track=False,
                api_enabled=True,
            ).to_dict()
        ]
        response = client.get("/tasks")

    assert response.status_code == 200
    data = response.json()
    assert data[0]["name"] == "create-domain"
    assert data[0]["doc"] == "Create a domain."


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


def test_list_task_health_returns_503_when_registry_not_ready(client):
    with patch(
        "fast_domain.invoke.api.routes.get_task_health_payload"
    ) as mock_health:
        mock_health.side_effect = TaskRegistryNotReadyError(
            "Task registry has not been built yet"
        )
        response = client.get("/tasks/health")

    assert response.status_code == 503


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
    db_manager,
    setup_task_logs_table,
):
    with db_manager.get_sync_transaction() as session:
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


def test_openapi_groups_task_endpoints_under_tasks_tag(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    paths = schema["paths"]
    task_operations = [
        paths["/tasks"]["get"],
        paths["/tasks/health"]["get"],
        paths["/tasks/{task_name}/run"]["post"],
        paths["/tasks/logs"]["get"],
        paths["/tasks/logs/{log_id}"]["get"],
    ]

    assert all(operation["tags"] == ["Tasks"] for operation in task_operations)


def test_openapi_exposes_task_logs_order_by_enum(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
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


def test_openapi_exposes_task_log_pattern_exclusion_query(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    parameters = schema["paths"]["/tasks/logs"]["get"]["parameters"]
    pattern_param = next(
        param for param in parameters if param["name"] == "exclude_task_name_patterns"
    )

    array_schema = pattern_param["schema"]["anyOf"][0]
    assert pattern_param["in"] == "query"
    assert array_schema["type"] == "array"
    assert array_schema["items"]["type"] == "string"
    assert pattern_param["schema"]["default"] == []


def test_openapi_exposes_task_log_created_at_range_queries(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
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


def test_openapi_exposes_task_metadata_schedule_fields(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    properties = schema["components"]["schemas"]["TaskMetadataResponse"]["properties"]

    for field_name in ("arq_cron", "arq_random"):
        field_schema = properties[field_name]
        assert any(item.get("type") == "object" for item in field_schema["anyOf"])
        assert any(item.get("type") == "null" for item in field_schema["anyOf"])


def test_openapi_exposes_task_metadata_expected_outcome_field(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    properties = schema["components"]["schemas"]["TaskMetadataResponse"]["properties"]
    field_schema = properties["expected_outcome"]
    assert any(item.get("type") == "object" for item in field_schema["anyOf"])
    assert any(item.get("type") == "null" for item in field_schema["anyOf"])


def test_openapi_exposes_task_health_endpoint(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    assert "/tasks/health" in schema["paths"]
    response_schema = schema["paths"]["/tasks/health"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]
    assert response_schema["$ref"] == "#/components/schemas/GenericListResponse_TaskHealthResponse_"
    health_properties = schema["components"]["schemas"]["TaskHealthResponse"]["properties"]
    assert health_properties["api_enabled"]["type"] == "boolean"


def test_openapi_exposes_task_parameter_metadata_fields(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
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


@pytest.mark.asyncio
async def test_post_invoke_tasks_run_sync_does_not_block_concurrent_requests(app):
    @app.get("/ping")
    async def ping():
        return {"ok": True}

    async def slow_execute(task_name: str):
        assert task_name == "backup"
        await asyncio.sleep(0.6)
        return TaskExecutionResult(
            status="success",
            stdout="slow task complete",
            stderr="",
            error_type="",
            error_message="",
            task_log_id=None,
        )

    transport = httpx.ASGITransport(app=app)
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
            started_at = time.perf_counter()
            slow_request = asyncio.create_task(
                async_client.post(
                    "/tasks/backup/run?mode=sync", json={"parameters": {}}
                )
            )
            await asyncio.sleep(0.05)

            ping_response = await async_client.get("/ping")
            ping_elapsed = time.perf_counter() - started_at
            slow_response = await slow_request

    assert ping_response.status_code == 200
    assert ping_response.json() == {"ok": True}
    assert ping_elapsed < 0.45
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


@pytest.mark.asyncio
async def test_arq_invoke_job_executes_async_task_body(
    setup_task_logs_table,
    monkeypatch,
):
    async def run_inline(
        task_obj,
        *,
        task_name,
        kwargs,
        require_api_enabled,
        tracking_mode,
        task_log_id,
    ):
        return await asyncio.to_thread(
            execute_task_object,
            task_obj,
            task_name=task_name,
            kwargs=kwargs,
            require_api_enabled=require_api_enabled,
            tracking_mode=tracking_mode,
        )

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        run_inline,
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
    db_manager,
    monkeypatch,
    tmp_path,
):
    from repom.config import config as repom_config

    db_file = "invoke_duplicate.sqlite3"
    original_sqlite = {
        "db_path": repom_config.sqlite.db_path,
        "db_file": repom_config.sqlite.db_file,
        "use_in_memory_for_tests": repom_config.sqlite.use_in_memory_for_tests,
    }
    monkeypatch.setenv("CONFIG_HOOK", "fast_domain.config_hook:hook_config")
    monkeypatch.setenv("SQLITE_USE_FILE_DB", "1")
    monkeypatch.setenv("SQLITE_DB_PATH", str(tmp_path))
    monkeypatch.setenv("SQLITE_DB_FILE", db_file)

    db_manager.dispose_sync()
    repom_config.sqlite.db_path = str(tmp_path)
    repom_config.sqlite.db_file = db_file
    repom_config.sqlite.use_in_memory_for_tests = False

    try:
        with db_manager.get_sync_transaction() as session:
            TaskLog.__table__.drop(bind=session.bind, checkfirst=True)
            TaskLog.__table__.create(bind=session.bind, checkfirst=True)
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
    finally:
        db_manager.dispose_sync()
        repom_config.sqlite.db_path = original_sqlite["db_path"]
        repom_config.sqlite.db_file = original_sqlite["db_file"]
        repom_config.sqlite.use_in_memory_for_tests = original_sqlite[
            "use_in_memory_for_tests"
        ]

    assert response.status_code == 409
    assert "Task 'ops.duplicate-report' is already running" in response.json()["detail"]


def test_post_invoke_tasks_run_not_found(client):
    with patch(
        "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess"
    ) as mock_execute:
        mock_execute.side_effect = TaskNotFoundError("Task 'nonexistent' not found")
        response = client.post("/tasks/nonexistent/run", json={"parameters": {}})

    assert response.status_code == 404


def test_post_invoke_tasks_run_api_disabled(client):
    with patch(
        "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess"
    ) as mock_execute:
        mock_execute.side_effect = TaskNotApiEnabledError(
            "Task 'disabled-task' is not API-enabled"
        )
        response = client.post("/tasks/disabled-task/run", json={"parameters": {}})

    assert response.status_code == 403


def test_post_invoke_tasks_run_returns_503_when_registry_not_ready(client):
    with patch(
        "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess"
    ) as mock_execute:
        mock_execute.side_effect = TaskRegistryNotReadyError("Task registry has not been built yet")
        response = client.post("/tasks/backup/run", json={"parameters": {}})

    assert response.status_code == 503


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


def test_post_invoke_tasks_run_unknown_parameter_returns_422(client):
    with patch(
        "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess"
    ) as mock_execute:
        mock_execute.side_effect = InvalidTaskExecutionParametersError(
            "Unknown task execution parameter(s): extra. Allowed parameter(s): destination.",
            unknown_parameters=["extra"],
            allowed_parameters=["destination"],
        )

        response = client.post(
            "/tasks/backup/run",
            json={"parameters": {"extra": True}},
        )

    assert response.status_code == 422
    assert "Unknown task execution parameter(s): extra" in response.json()["detail"]


def test_post_invoke_tasks_run_type_mismatch_returns_422(client):
    with patch(
        "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess"
    ) as mock_execute:
        mock_execute.side_effect = InvalidTaskExecutionParametersError(
            "Invalid task execution parameter value(s): retries must be int, got str."
        )

        response = client.post(
            "/tasks/backup/run",
            json={"parameters": {"retries": "2"}},
        )

    assert response.status_code == 422
    assert "retries must be int, got str" in response.json()["detail"]


def test_post_invoke_tasks_run_rejects_non_object_parameters(client):
    response = client.post(
        "/tasks/backup/run",
        json={"parameters": ["destination"]},
    )

    assert response.status_code == 422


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


def test_post_invoke_tasks_run_error(client):
    with patch(
        "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess"
    ) as mock_execute:
        mock_execute.side_effect = RuntimeError("Database connection failed")
        response = client.post("/tasks/backup/run", json={"parameters": {}})

    assert response.status_code == 500
    assert response.json()["detail"] == "Task execution failed"
    assert "Database connection failed" not in response.text
