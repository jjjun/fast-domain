"""Tests for FastAPI query integration with FilterParams."""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import Field, ValidationError

from fast_domain.repom import FilterParams


class ConstrainedFilterParams(FilterParams):
    age: int | None = Field(default=None, ge=0)
    code: str | None = Field(default=None, pattern="^[a-z]+$")


class RestrictedFilterParams(FilterParams):
    _excluded_from_query = {"secret"}

    name: str | None = None
    secret: str | None = None
    _internal_id: int | None = None


class ListFilterParams(FilterParams):
    tags: list[str] | None = None
    constrained_tags: list[str] | None = Field(default=None, max_length=3)
    name: str | None = None


class SmallListFilterParams(ListFilterParams):
    _max_query_list_items = 2


class DeclaredFilterParams(FilterParams):
    name: str | None = None


def _build_filter_params_app() -> FastAPI:
    app = FastAPI()

    @app.get("/filters")
    def read_filters(
        filters: ConstrainedFilterParams = Depends(
            ConstrainedFilterParams.as_query_depends()
        ),
    ):
        return filters.model_dump()

    return app


def _build_restricted_filter_params_app() -> FastAPI:
    app = FastAPI()

    @app.get("/restricted-filters")
    def read_filters(
        filters: RestrictedFilterParams = Depends(
            RestrictedFilterParams.as_query_depends()
        ),
    ):
        return filters.model_dump()

    return app


def _build_list_filter_params_app(filter_params_class) -> FastAPI:
    app = FastAPI()
    query_depends = filter_params_class.as_query_depends()

    @app.get("/list-filters")
    def read_filters(filters: filter_params_class = Depends(query_depends)):
        return filters.model_dump()

    return app


def _build_declared_filter_params_app() -> FastAPI:
    app = FastAPI()

    @app.get("/declared-filters")
    def read_filters(
        filters: DeclaredFilterParams = Depends(
            DeclaredFilterParams.as_query_depends()
        ),
    ):
        return filters.model_dump()

    return app


@pytest.mark.parametrize("option", ["limit", "offset", "order_by"])
def test_filter_params_rejects_undeclared_find_options(option):
    with pytest.raises(ValidationError):
        DeclaredFilterParams(**{option: "value"})


def test_filter_params_query_dependency_exposes_only_declared_fields():
    client = TestClient(_build_declared_filter_params_app())

    parameters = client.get("/openapi.json").json()["paths"][
        "/declared-filters"
    ]["get"]["parameters"]

    assert [parameter["name"] for parameter in parameters] == ["name"]


@pytest.mark.parametrize(
    ("params", "field_name"),
    [({"age": -1}, "age"), ({"code": "ABC"}, "code")],
)
def test_filter_params_constraint_violations_return_422(params, field_name):
    client = TestClient(_build_filter_params_app())

    response = client.get("/filters", params=params)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", field_name]


def test_excluded_and_private_fields_are_not_query_parameters():
    client = TestClient(_build_restricted_filter_params_app())

    response = client.get(
        "/restricted-filters?name=public&secret=hidden&_internal_id=123"
    )

    assert response.status_code == 200
    assert response.json() == {"name": "public", "secret": None}

    parameters = client.get("/openapi.json").json()["paths"][
        "/restricted-filters"
    ]["get"]["parameters"]
    assert [parameter["name"] for parameter in parameters] == ["name"]


def test_list_query_filter_accepts_default_limit():
    client = TestClient(_build_list_filter_params_app(ListFilterParams))

    response = client.get(
        "/list-filters", params=[("tags", str(index)) for index in range(100)]
    )

    assert response.status_code == 200
    assert len(response.json()["tags"]) == 100


def test_list_query_filter_over_default_limit_returns_422_with_query_location():
    client = TestClient(_build_list_filter_params_app(ListFilterParams))

    response = client.get(
        "/list-filters", params=[("tags", str(index)) for index in range(101)]
    )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", "tags"]


def test_list_query_filter_limit_can_be_overridden():
    client = TestClient(_build_list_filter_params_app(SmallListFilterParams))

    within_limit = client.get(
        "/list-filters", params=[("tags", str(index)) for index in range(2)]
    )
    over_limit = client.get(
        "/list-filters", params=[("tags", str(index)) for index in range(3)]
    )

    assert within_limit.status_code == 200
    assert over_limit.status_code == 422
    assert over_limit.json()["detail"][0]["loc"] == ["query", "tags"]


def test_list_query_filter_field_max_length_takes_precedence():
    client = TestClient(_build_list_filter_params_app(SmallListFilterParams))

    response = client.get(
        "/list-filters",
        params=[("constrained_tags", value) for value in ("a", "b", "c")],
    )

    assert response.status_code == 200
    assert response.json()["constrained_tags"] == ["a", "b", "c"]


def test_default_list_limit_does_not_apply_to_scalar_query_fields():
    client = TestClient(_build_list_filter_params_app(SmallListFilterParams))

    response = client.get("/list-filters", params={"name": "a" * 101})

    assert response.status_code == 200
    assert response.json()["name"] == "a" * 101
