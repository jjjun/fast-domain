from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from repom.database import _db_manager, get_reusable_sync_session
from sqlalchemy import delete, text

from fast_domain.auth.models import User
from fast_domain.invoke.models import TaskLog
from fast_domain.invoke.service import TaskExecutionResult
from fast_domain.testing import authenticated_request, create_test_user_with_role
from tests.factories import UserFactory


@pytest.fixture
def invoke_auth_app(test_config):
    from fast_domain.auth.api.routes import create_auth_router
    from fast_domain.invoke.api.routes import create_task_router

    test_config.auth.enable = True
    test_config.auth.allow_user_registration = True
    app = FastAPI()
    app.include_router(create_auth_router())
    app.include_router(create_task_router())
    return app


@pytest.fixture
def invoke_auth_client(auth_client_factory, invoke_auth_app) -> TestClient:
    return auth_client_factory(
        invoke_auth_app,
        auth_config={"allow_user_registration": True},
    )


@pytest.fixture
def setup_task_logs_table():
    with _db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)
        TaskLog.__table__.create(bind=session.bind, checkfirst=True)
    yield
    with _db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)


def test_task_list_requires_admin_authentication(invoke_auth_client: TestClient):
    response = invoke_auth_client.get("/tasks")
    assert response.status_code == 401


def test_task_list_forbids_non_admin_user(invoke_auth_client: TestClient):
    user_auth = create_test_user_with_role(
        invoke_auth_client,
        email="tasks-user@example.com",
        role="user",
    )

    response = authenticated_request(
        invoke_auth_client,
        "GET",
        "/tasks",
        user_auth["access_token"],
    )
    assert response.status_code == 403


def test_task_list_allows_admin_user(invoke_auth_client: TestClient):
    admin_auth = create_test_user_with_role(
        invoke_auth_client,
        email="tasks-admin@example.com",
        role="admin",
    )

    with patch(
        "fast_domain.invoke.api.routes.get_api_enabled_task_payloads",
        return_value=[],
    ):
        response = authenticated_request(
            invoke_auth_client,
            "GET",
            "/tasks",
            admin_auth["access_token"],
        )
    assert response.status_code == 200


def test_task_logs_require_admin_user(
    invoke_auth_client: TestClient,
    setup_task_logs_table,
):
    user_auth = create_test_user_with_role(
        invoke_auth_client,
        email="task-logs-user@example.com",
        role="user",
    )

    forbidden = authenticated_request(
        invoke_auth_client,
        "GET",
        "/tasks/logs",
        user_auth["access_token"],
    )
    assert forbidden.status_code == 403

    admin_auth = create_test_user_with_role(
        invoke_auth_client,
        email="task-logs-admin@example.com",
        role="admin",
    )
    allowed = authenticated_request(
        invoke_auth_client,
        "GET",
        "/tasks/logs",
        admin_auth["access_token"],
    )
    assert allowed.status_code == 200


def test_task_logs_and_auth_me_leave_no_idle_postgres_transactions(
    setup_task_logs_table,
):
    engine = _db_manager.get_sync_engine()
    if engine.dialect.name != "postgresql":
        pytest.skip("pg_stat_activity regression check requires PostgreSQL")

    email = "idle-session-admin@example.com"
    password = "adminpass123"
    admin = UserFactory.with_password(password, email=email, role="admin")

    with _db_manager.get_sync_transaction() as session:
        session.execute(delete(User).where(User.email == email))
        session.add(admin)
        session.add(TaskLog(task_name="idle.check", status="success"))

    app = FastAPI()
    from fast_domain.auth.api.routes import create_auth_router
    from fast_domain.invoke.api.routes import create_task_router

    app.include_router(create_auth_router())
    app.include_router(create_task_router())
    client = TestClient(app)

    login_response = client.post(
        "/auth/login",
        data={"username": email, "password": password},
    )
    assert login_response.status_code == 200
    token = login_response.json()["access_token"]

    task_logs_response = authenticated_request(
        client,
        "GET",
        "/tasks/logs",
        token,
    )
    assert task_logs_response.status_code == 200

    me_response = authenticated_request(client, "GET", "/auth/me", token)
    assert me_response.status_code == 200

    with get_reusable_sync_session() as session:
        idle_count = session.execute(
            text(
                """
                SELECT count(*)
                FROM pg_stat_activity
                WHERE datname = current_database()
                  AND pid <> pg_backend_pid()
                  AND state = 'idle in transaction'
                  AND (
                    query ILIKE '%task_logs%'
                    OR query ILIKE '%auth_users%'
                  )
                """
            )
        ).scalar_one()

    assert idle_count == 0


def test_task_run_requires_admin_user(invoke_auth_client: TestClient):
    user_auth = create_test_user_with_role(
        invoke_auth_client,
        email="task-run-user@example.com",
        role="user",
    )

    with patch(
        "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess"
    ) as mock_execute:
        forbidden = authenticated_request(
            invoke_auth_client,
            "POST",
            "/tasks/backup/run",
            user_auth["access_token"],
            json={"parameters": {}},
        )
        assert forbidden.status_code == 403
        mock_execute.assert_not_called()

    admin_auth = create_test_user_with_role(
        invoke_auth_client,
        email="task-run-admin@example.com",
        role="admin",
    )

    with patch(
        "fast_domain.invoke.api.routes.execute_invoke_task_in_subprocess"
    ) as mock_execute:
        mock_execute.return_value = TaskExecutionResult(
            status="success",
            stdout="ok",
            stderr="",
            error_type="",
            error_message="",
            task_log_id=1,
        )
        allowed = authenticated_request(
            invoke_auth_client,
            "POST",
            "/tasks/backup/run",
            admin_auth["access_token"],
            json={"parameters": {}},
        )
        assert allowed.status_code == 200
