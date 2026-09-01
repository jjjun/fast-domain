"""Tests for fast_domain.repom.build_order_by_query_depends

Adopted from repom's tests/unit_tests/test_order_by_openapi.py (removed in
repom commit 911f155 along with build_order_by_query_depends itself). Only
the four tests that exercise the FastAPI dependency moved here; the
introspection-only tests (get_order_by_columns, get_order_by_values,
get_order_by_default_value, parse_order_by, VirtualColumnError) stayed in
repom as tests/unit_tests/test_order_by_introspection.py, since those helpers
stayed in repom.

The original tests carried a FASTAPI_AVAILABLE skip guard that existed only
because repom had fastapi as an optional dev dependency; fast-domain depends
on fastapi unconditionally, so the guard is dropped here.
"""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from repom import BaseRepository
from repom.models.base_model import BaseModel
from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from fast_domain.repom import build_order_by_query_depends


class OrderByOpenAPIModel(BaseModel):
    __tablename__ = "order_by_openapi_items"

    name: Mapped[str] = mapped_column(String(100))
    priority: Mapped[int] = mapped_column(Integer, default=0)


class OrderByRepository(BaseRepository[OrderByOpenAPIModel]):
    allowed_order_columns = ["id", "name", "priority", "title", "created_at"]
    default_order_by = "priority:desc"

    def __init__(self, session):
        super().__init__(OrderByOpenAPIModel, session)


class BareDefaultOrderRepository(BaseRepository[OrderByOpenAPIModel]):
    allowed_order_columns = ["id", "name", "priority"]
    default_order_by = "priority"

    def __init__(self, session):
        super().__init__(OrderByOpenAPIModel, session)


class VirtualOrderByRepository(BaseRepository[OrderByOpenAPIModel]):
    allowed_order_columns = ["id", "name", "priority", "rating"]
    virtual_order_columns = ["rating"]
    default_order_by = "priority:desc"

    def __init__(self, session):
        super().__init__(OrderByOpenAPIModel, session)


def _find_enum_schemas(node, matches: list):
    if isinstance(node, dict):
        if "enum" in node:
            matches.append(node["enum"])
        for value in node.values():
            _find_enum_schemas(value, matches)
    elif isinstance(node, list):
        for item in node:
            _find_enum_schemas(item, matches)


def test_build_order_by_query_depends_returns_default_dict_shape():
    app = FastAPI()

    @app.get("/items")
    def read_items(
        order_params: dict = Depends(build_order_by_query_depends(OrderByRepository)),
    ):
        return order_params

    client = TestClient(app)

    assert client.get("/items").json() == {"order_by": "priority:desc"}
    assert client.get("/items?order_by=name:asc").json() == {"order_by": "name:asc"}


def test_build_order_by_query_depends_exposes_enum_in_openapi():
    app = FastAPI()

    @app.get("/items")
    def read_items(
        order_params: dict = Depends(build_order_by_query_depends(OrderByRepository)),
    ):
        return order_params

    client = TestClient(app)
    schema = client.get("/openapi.json").json()

    enum_matches = []
    _find_enum_schemas(schema, enum_matches)

    assert [
        "id:asc",
        "id:desc",
        "name:asc",
        "name:desc",
        "priority:asc",
        "priority:desc",
    ] in enum_matches

    operation = schema["paths"]["/items"]["get"]
    parameters = operation["parameters"]
    order_by_param = next(param for param in parameters if param["name"] == "order_by")
    assert order_by_param["required"] is False


def test_build_order_by_query_depends_exposes_virtual_enum_in_openapi():
    app = FastAPI()

    @app.get("/items")
    def read_items(
        order_params: dict = Depends(
            build_order_by_query_depends(VirtualOrderByRepository)
        ),
    ):
        return order_params

    client = TestClient(app)
    schema = client.get("/openapi.json").json()

    enum_matches = []
    _find_enum_schemas(schema, enum_matches)

    assert [
        "id:asc",
        "id:desc",
        "name:asc",
        "name:desc",
        "priority:asc",
        "priority:desc",
        "rating:asc",
        "rating:desc",
    ] in enum_matches


def test_build_order_by_query_depends_rejects_invalid_string_default():
    with pytest.raises(
        ValueError,
        match="canonical format 'column:asc' or 'column:desc'",
    ):
        build_order_by_query_depends(BareDefaultOrderRepository)
