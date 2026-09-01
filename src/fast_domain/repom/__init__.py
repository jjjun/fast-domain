"""FastAPI-facing helpers that repom no longer hosts.

repom is a generic SQLAlchemy persistence package and never imports fastapi.
The three Web-layer helpers repom used to carry (schema autogeneration from
mapped_column metadata, and FastAPI Depends() builders for order_by and
filter params) live here instead. Generic repom APIs (BaseRepository,
AsyncBaseRepository, introspection helpers, etc.) keep being imported from
repom directly.
"""

from fast_domain.repom.base_model_auto import BaseModelAuto, SchemaGenerationError
from fast_domain.repom.filter_params import FilterParams
from fast_domain.repom.order_by import build_order_by_query_depends

__all__ = [
    "BaseModelAuto",
    "SchemaGenerationError",
    "FilterParams",
    "build_order_by_query_depends",
]
