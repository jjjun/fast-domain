"""Tests for FastAPI query integration with FilterParams."""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import Field

from fast_domain.repom import FilterParams


class ConstrainedFilterParams(FilterParams):
    age: int | None = Field(default=None, ge=0)
    code: str | None = Field(default=None, pattern="^[a-z]+$")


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


@pytest.mark.parametrize(
    ("params", "field_name"),
    [({"age": -1}, "age"), ({"code": "ABC"}, "code")],
)
def test_filter_params_constraint_violations_return_422(params, field_name):
    client = TestClient(_build_filter_params_app())

    response = client.get("/filters", params=params)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", field_name]
