"""Compatibility layer for CRUD endpoint decorators.

All decorator implementations now live under `fast_domain.endpoints`.
This module re-exports the same symbols to preserve backward compatibility.
"""

from fast_domain.endpoints import (  # noqa: F401
    _call_with_optional_result,
    _call_with_optional_result_async,
    _fetch_model_by_lookup,
    _fetch_model_by_lookup_async,
    _hide_parameter_from_signature,
    create_endpoint,
    delete_endpoint,
    list_endpoint,
    read_endpoint,
    update_endpoint,
)

__all__ = [
    "list_endpoint",
    "read_endpoint",
    "create_endpoint",
    "update_endpoint",
    "delete_endpoint",
    "_hide_parameter_from_signature",
    "_call_with_optional_result",
    "_call_with_optional_result_async",
    "_fetch_model_by_lookup",
    "_fetch_model_by_lookup_async",
]
