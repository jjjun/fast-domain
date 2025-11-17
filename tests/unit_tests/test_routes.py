"""Unit tests for router discovery."""
import pytest
from unittest.mock import Mock, patch
from types import ModuleType

from fast_domain.routes import (
    discover_routers,
    _iter_configured_route_modules,
    _iter_router_attributes,
    _validate_router,
)
from fastapi import APIRouter


def test_discover_routers_empty():
    """Test discover_routers with no configured paths."""
    from fast_domain.config import config

    original_paths = config.router_paths
    try:
        config.router_paths = None
        routers = discover_routers()
        assert routers == ()
    finally:
        config.router_paths = original_paths


def test_iter_router_attributes_with_router():
    """Test _iter_router_attributes with module having router attribute."""
    module = ModuleType("test_module")
    router = APIRouter()
    module.router = router

    result = list(_iter_router_attributes(module))
    assert len(result) == 1
    assert result[0] == ("router", router)


def test_iter_router_attributes_with_routers_tuple():
    """Test _iter_router_attributes with module having ROUTERS tuple."""
    module = ModuleType("test_module")
    router1 = APIRouter()
    router2 = APIRouter()
    module.ROUTERS = (router1, router2)

    result = list(_iter_router_attributes(module))
    assert len(result) == 2


def test_iter_router_attributes_no_router():
    """Test _iter_router_attributes with module having no router."""
    module = ModuleType("test_module")

    result = list(_iter_router_attributes(module))
    assert len(result) == 0


def test_validate_router_valid():
    """Test _validate_router with valid router."""
    module = ModuleType("test_module")
    router = APIRouter()

    # Should not raise
    _validate_router(module, router)


def test_validate_router_invalid():
    """Test _validate_router with invalid router."""
    module = ModuleType("test_module")
    invalid_router = "not a router"

    with pytest.raises(TypeError, match="must expose FastAPI APIRouter instances"):
        _validate_router(module, invalid_router)
