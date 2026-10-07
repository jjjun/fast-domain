"""Tests for fast_domain.dependencies list-endpoint helpers."""

from __future__ import annotations

import inspect
import warnings

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

import fast_domain.dependencies as dependencies
from fast_domain.dependencies import (
    MAX_PAGE_SIZE,
    async_find_and_serialize,
    find_and_serialize,
    pagination_params,
    update_model_fields,
)
from fast_domain.endpoints import list_endpoint
from fast_domain.exceptions import ValidationError
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.repository import TaskLogFilterParams, TaskLogRepository
from fast_domain.invoke.schemas import TaskLogResponse
from fast_domain.repom import build_order_by_query_depends
from fast_domain.schemas import GenericListResponse

pytestmark = pytest.mark.usefixtures("clean_task_logs")


class _UpdateFields(BaseModel):
    name: str | None = None
    internal: str | None = None


class _UpdateTarget:
    def __init__(self):
        self.name = "original name"
        self.internal = "original internal"


class _AllowlistedUpdateTarget(_UpdateTarget):
    updatable_fields = {"name"}


class _UnrestrictedUpdateTarget(_UpdateTarget):
    updatable_fields = None


def test_update_model_fields_rejects_disallowed_fields_before_mutating_model():
    model = _AllowlistedUpdateTarget()

    with pytest.raises(ValidationError, match="internal"):
        update_model_fields(model, _UpdateFields(name="updated", internal="secret"))

    assert model.name == "original name"
    assert model.internal == "original internal"


def test_update_model_fields_accepts_allowlisted_fields():
    model = _AllowlistedUpdateTarget()

    update_model_fields(model, _UpdateFields(name="updated"))

    assert model.name == "updated"
    assert model.internal == "original internal"


def test_update_model_fields_without_class_allowlist_keeps_existing_behavior():
    model_without_attribute = _UpdateTarget()
    model_with_none_allowlist = _UnrestrictedUpdateTarget()
    update = _UpdateFields(name="updated", internal="updated internal")

    update_model_fields(model_without_attribute, update)
    update_model_fields(model_with_none_allowlist, update)

    for model in (model_without_attribute, model_with_none_allowlist):
        assert model.name == "updated"
        assert model.internal == "updated internal"


def test_update_model_fields_explicit_allowlist_replaces_class_allowlist():
    model = _AllowlistedUpdateTarget()

    update_model_fields(
        model,
        _UpdateFields(internal="updated internal"),
        allowed_fields={"internal"},
    )

    assert model.name == "original name"
    assert model.internal == "updated internal"


def test_update_model_fields_can_opt_out_of_allowlist():
    model = _AllowlistedUpdateTarget()

    update_model_fields(
        model,
        _UpdateFields(internal="updated internal"),
        allowed_fields=None,
    )

    assert model.internal == "updated internal"


def test_update_model_fields_exclusions_are_applied_before_allowlist_check():
    model = _AllowlistedUpdateTarget()

    update_model_fields(
        model,
        _UpdateFields(name="updated", internal="updated internal"),
        exclude_fields={"name", "internal"},
    )

    assert model.name == "original name"
    assert model.internal == "original internal"


def test_update_model_fields_ignores_instance_allowlist_attribute():
    model = _AllowlistedUpdateTarget()
    model.updatable_fields = {"internal"}

    with pytest.raises(ValidationError, match="internal"):
        update_model_fields(model, _UpdateFields(internal="updated internal"))

    assert model.internal == "original internal"


def test_pagination_params_defaults_include_a_limit():
    """find_and_serialize relies on pagination always carrying an explicit
    limit; assert the declared defaults still provide one so this guarantee
    does not silently drift to None.
    """
    parameters = inspect.signature(pagination_params).parameters
    assert parameters["offset"].default.default == 0
    assert parameters["limit"].default.default == 10


def test_find_and_serialize_with_default_pagination_does_not_warn(
    db_test
):
    """The default list-endpoint pagination (offset=0, limit=10, as produced
    by pagination_params()) must reach repo.find() as an explicit limit, so
    it never triggers repom's "find() was called without a limit"
    RuntimeWarning.
    """
    default_pagination = {"offset": 0, "limit": 10}

    with db_test() as session:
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


def test_find_and_serialize_empty_page_preserves_count(db_test):
    with db_test() as session:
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


class _ScopedCountRepository:
    records = [
        {"id": 1, "allowed": True, "deleted": False},
        {"id": 2, "allowed": False, "deleted": False},
        {"id": 3, "allowed": True, "deleted": True},
        {"id": 4, "allowed": False, "deleted": True},
    ]

    def __init__(self):
        self.count_calls = []
        self.count_by_params_calls = []

    @staticmethod
    def _matching_records(filters=None, include_deleted=False):
        return [
            record
            for record in _ScopedCountRepository.records
            if (include_deleted or not record["deleted"])
            and all(predicate(record) for predicate in filters or [])
        ]

    def find(
        self,
        *,
        params=None,
        filters=None,
        include_deleted=False,
        offset=0,
        limit=None,
        **query_params,
    ):
        records = self._matching_records(filters, include_deleted)
        return records[offset : offset + limit]

    def count(self, *, params=None, filters=None, include_deleted=False):
        self.count_calls.append((params, filters, include_deleted))
        return len(self._matching_records(filters, include_deleted))

    def count_by_params(self, params=None):
        self.count_by_params_calls.append(params)
        return 23


class _AsyncScopedCountRepository(_ScopedCountRepository):
    async def find(self, **query_params):
        return super().find(**query_params)

    async def count(self, *, params=None, filters=None, include_deleted=False):
        return super().count(
            params=params,
            filters=filters,
            include_deleted=include_deleted,
        )

    async def count_by_params(self, params=None):
        return super().count_by_params(params)


@pytest.fixture(params=("sync", "async"), ids=("sync", "async"))
def scoped_count_finder(request, monkeypatch):
    is_async = request.param == "async"
    repository = (
        _AsyncScopedCountRepository() if is_async else _ScopedCountRepository()
    )
    monkeypatch.setattr(
        dependencies,
        "create_repository_instance",
        lambda repository_class, session: repository,
    )

    async def find(**kwargs):
        finder = async_find_and_serialize if is_async else find_and_serialize
        result = finder(
            type(repository),
            None,
            {"offset": 0, "limit": 10},
            {"order_by": None},
            include_count=True,
            session=object(),
            **kwargs,
        )
        return await result if is_async else result

    return repository, find


def _is_allowed(record):
    return record["allowed"]


async def test_find_and_serialize_counts_query_modifier_filters(scoped_count_finder):
    repository, find = scoped_count_finder

    def add_filter(query_params, repo):
        query_params["filters"] = [_is_allowed]

    result = await find(query_modifier=add_filter)

    assert result["total"] == len(result["items"]) == 1
    assert repository.count_calls == [(None, [_is_allowed], False)]
    assert repository.count_by_params_calls == []


async def test_find_and_serialize_counts_query_modifier_include_deleted(
    scoped_count_finder,
):
    repository, find = scoped_count_finder

    def include_deleted(query_params, repo):
        query_params["include_deleted"] = True

    result = await find(query_modifier=include_deleted)

    assert result["total"] == len(result["items"]) == 4
    assert repository.count_calls == [(None, None, True)]
    assert repository.count_by_params_calls == []


async def test_find_and_serialize_uses_count_by_params_without_query_modifier_scope(
    scoped_count_finder,
):
    repository, find = scoped_count_finder

    def add_options(query_params, repo):
        query_params["options"] = []

    result = await find(query_modifier=add_options)

    assert result["total"] == 23
    assert repository.count_by_params_calls == [None]
    assert repository.count_calls == []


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


def test_pagination_params_rejects_limit_over_max_page_size(db_test):
    """repom's find() raises ValueError once limit exceeds the repository's
    max_limit; pagination_params must reject the oversized page with a 422
    before the request ever reaches repo.find(), instead of surfacing an
    unhandled 500 (#391).
    """
    client = TestClient(_build_task_logs_app())

    response = client.get("/tasks/logs", params={"limit": MAX_PAGE_SIZE + 1})

    assert response.status_code == 422


def test_pagination_params_allows_limit_at_max_page_size(db_test):
    client = TestClient(_build_task_logs_app())

    response = client.get("/tasks/logs", params={"limit": MAX_PAGE_SIZE})

    assert response.status_code == 200
