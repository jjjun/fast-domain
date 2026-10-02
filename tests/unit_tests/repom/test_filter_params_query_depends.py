"""Tests for FastAPI query integration with FilterParams."""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import Field

from fast_domain.repom import FilterParams


class ConstrainedFilterParams(FilterParams):
    age: int | None = Field(default=None, ge=0)
    code: str | None = Field(default=None, pattern="^[a-z]+$")


class RestrictedFilterParams(FilterParams):
    _excluded_from_query = {"secret"}

    name: str | None = None
    secret: str | None = None
    _internal_id: int | None = None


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
