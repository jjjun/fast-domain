"""Tests for fast_domain.dependencies list-endpoint helpers."""

from __future__ import annotations

import inspect
import warnings

import pytest
from repom.database import DatabaseManager

from fast_domain.dependencies import find_and_serialize, pagination_params
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.repository import TaskLogRepository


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
