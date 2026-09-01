"""FastAPI order_by dependency built on repom's order_by introspection.

repom keeps the framework-agnostic introspection helpers
(get_order_by_values, get_order_by_default_value, ...); this module builds
the FastAPI Depends() callable on top of them. It was moved out of repom
(repom commit 911f155) because repom itself never imports fastapi.
"""

from __future__ import annotations

import inspect
from enum import Enum
from typing import Optional

from fastapi import Query
from repom.repositories import get_order_by_default_value, get_order_by_values


def build_order_by_query_depends(
    repository_class: type,
    *,
    description: str | None = None,
):
    """Build a FastAPI dependency that exposes canonical order_by enum values."""
    allowed_values = get_order_by_values(repository_class)
    default_value = get_order_by_default_value(repository_class)

    enum_name = f"{repository_class.__name__}OrderBy"
    members = {
        value.replace(":", "_").replace("-", "_").upper(): value
        for value in allowed_values
    }
    order_by_enum = Enum(enum_name, members, type=str)

    query_description = description or (
        f"Sort order for {repository_class.__name__}. "
        "Use canonical form 'column:asc' or 'column:desc'."
    )

    default_enum = order_by_enum(default_value) if default_value is not None else None
    query_param = Query(default_enum, description=query_description)

    def query_depends(**kwargs):
        order_by = kwargs.get("order_by")
        if order_by is None:
            return {"order_by": None}
        return {"order_by": order_by.value}

    query_depends.__name__ = f"{repository_class.__name__}_order_by_depends"
    query_depends.__annotations__ = {"order_by": Optional[order_by_enum]}
    query_depends.__signature__ = inspect.Signature(
        parameters=[
            inspect.Parameter(
                name="order_by",
                kind=inspect.Parameter.KEYWORD_ONLY,
                default=query_param,
                annotation=Optional[order_by_enum],
            )
        ],
        return_annotation=dict,
    )

    return query_depends
