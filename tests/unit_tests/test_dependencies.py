"""Tests for fast_domain.dependencies list-endpoint helpers."""

from __future__ import annotations

import inspect
import warnings

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from repom.database import DatabaseManager

from fast_domain.dependencies import (
    MAX_PAGE_SIZE,
    find_and_serialize,
    pagination_params,
)
from fast_domain.endpoints import list_endpoint
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.repository import TaskLogFilterParams, TaskLogRepository
from fast_domain.invoke.schemas import TaskLogResponse
from fast_domain.repom import build_order_by_query_depends
from fast_domain.schemas import GenericListResponse


@pytest.fixture
def db_manager():
    return DatabaseManager()


@pytest.fixture
def task_logs_table(db_manager):
    with db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)
        TaskLog.__table__.create(bind=session.bind, checkfirst=True)
    yield
    with db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)


def test_pagination_params_defaults_include_a_limit():
    """find_and_serialize relies on pagination always carrying an explicit
    limit; assert the declared defaults still provide one so this guarantee
    does not silently drift to None.
    """
    parameters = inspect.signature(pagination_params).parameters
    assert parameters["offset"].default.default == 0
    assert parameters["limit"].default.default == 10


def test_find_and_serialize_with_default_pagination_does_not_warn(
    db_manager, task_logs_table
):
    """The default list-endpoint pagination (offset=0, limit=10, as produced
    by pagination_params()) must reach repo.find() as an explicit limit, so
    it never triggers repom's "find() was called without a limit"
    RuntimeWarning.
    """
    default_pagination = {"offset": 0, "limit": 10}

    with db_manager.get_sync_transaction() as session:
        session.add(
            TaskLog(
                task_name="alpha.run",
                status=TaskStatus.success.value,
                error_type="",
                message="",
                pid=1000,
            )
        )
        session.flush()

        with warnings.catch_warnings():
            warnings.simplefilter("error", RuntimeWarning)
            result = find_and_serialize(
                TaskLogRepository,
                None,
                default_pagination,
                {"order_by": None},
                include_count=True,
                session=session,
            )

    assert result["total"] == 1
    assert len(result["items"]) == 1


def test_find_and_serialize_empty_page_preserves_count(db_manager, task_logs_table):
    with db_manager.get_sync_transaction() as session:
        session.add(
            TaskLog(
                task_name="alpha.run",
                status=TaskStatus.success.value,
                error_type="",
                message="",
                pid=1000,
            )
        )
        session.flush()

        result = find_and_serialize(
            TaskLogRepository,
            None,
            {"offset": 100, "limit": 10},
            {"order_by": None},
            include_count=True,
            session=session,
        )

    assert result == {"total": 1, "items": []}


def _build_task_logs_app() -> FastAPI:
    app = FastAPI()

    @app.get("/tasks/logs", response_model=GenericListResponse[TaskLogResponse])
    @list_endpoint(TaskLogRepository)
    def list_task_logs(
        pagination: dict = Depends(pagination_params),
        order_params: dict = Depends(build_order_by_query_depends(TaskLogRepository)),
        filter_params: TaskLogFilterParams = Depends(TaskLogFilterParams.as_query_depends()),
    ):
        pass

    return app


def test_pagination_params_rejects_limit_over_max_page_size(task_logs_table):
    """repom's find() raises ValueError once limit exceeds the repository's
    max_limit; pagination_params must reject the oversized page with a 422
    before the request ever reaches repo.find(), instead of surfacing an
    unhandled 500 (#391).
    """
    client = TestClient(_build_task_logs_app())

    response = client.get("/tasks/logs", params={"limit": MAX_PAGE_SIZE + 1})

    assert response.status_code == 422


def test_pagination_params_allows_limit_at_max_page_size(task_logs_table):
    client = TestClient(_build_task_logs_app())

    response = client.get("/tasks/logs", params={"limit": MAX_PAGE_SIZE})

    assert response.status_code == 200
