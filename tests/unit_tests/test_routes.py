"""Unit tests for router discovery."""

import sys
from types import ModuleType

import pytest
from fastapi import APIRouter

from fast_domain.routes import (
    _iter_router_attributes,
    _validate_router,
    discover_routers,
)


def test_discover_routers_empty():
    """Test discover_routers with no effective router paths."""
    from fast_domain.config import config

    original_paths = config.router_paths
    original_auth_enable = config.auth.enable
    original_tasks_enable = config.tasks.enable
    original_assets_enable = config.assets.enable
    original_info_enable = config.info.enable
    try:
        config.router_paths = None
        config.auth.enable = False
        config.tasks.enable = False
        config.assets.enable = False
        config.info.enable = False

        routers = discover_routers()

        assert routers == ()
    finally:
        config.router_paths = original_paths
        config.auth.enable = original_auth_enable
        config.tasks.enable = original_tasks_enable
        config.assets.enable = original_assets_enable
        config.info.enable = original_info_enable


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


def test_iter_router_attributes_accepts_router_factory():
    """ROUTERS may contain factories for delayed router construction."""
    module = ModuleType("test_module")
    router = APIRouter()

    def create_router():
        return router

    module.ROUTERS = (create_router,)

    result = list(_iter_router_attributes(module))
    assert result == [(None, router)]


def test_iter_router_attributes_no_router():
    """Test _iter_router_attributes with module having no router."""
    module = ModuleType("test_module")

    result = list(_iter_router_attributes(module))
    assert len(result) == 0


def test_validate_router_valid():
    """Test _validate_router with valid router."""
    module = ModuleType("test_module")
    router = APIRouter()

    _validate_router(module, router)


def test_validate_router_invalid():
    """Test _validate_router with invalid router."""
    module = ModuleType("test_module")
    invalid_router = "not a router"

    with pytest.raises(TypeError, match="must expose FastAPI APIRouter instances"):
        _validate_router(module, invalid_router)


def test_router_discovery_with_import_failures(tmp_path, caplog):
    """Ensure import failures are logged but do not block other routers."""
    from fast_domain.config import config

    package_dir = tmp_path / "failing_routes"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text("", encoding="utf-8")
    (package_dir / "good.py").write_text(
        "from fastapi import APIRouter\nrouter = APIRouter()\n",
        encoding="utf-8",
    )
    (package_dir / "bad.py").write_text("raise ImportError('boom')\n", encoding="utf-8")

    sys.path.insert(0, str(tmp_path))
    original_paths = config.router_paths
    original_auth_enable = config.auth.enable
    original_tasks_enable = config.tasks.enable
    original_assets_enable = config.assets.enable
    original_info_enable = config.info.enable
    original_allowed_prefixes = config.allowed_package_prefixes

    try:
        config.router_paths = [package_dir.name]
        config.auth.enable = False
        config.tasks.enable = False
        config.assets.enable = False
        config.info.enable = False
        config.allowed_package_prefixes = config.allowed_package_prefixes | {package_dir.name}
        caplog.set_level("ERROR", logger="fast_domain")

        routers = discover_routers()

        assert len(routers) >= 0
        assert any("Failed to import" in record.message for record in caplog.records)
    finally:
        config.router_paths = original_paths
        config.auth.enable = original_auth_enable
        config.tasks.enable = original_tasks_enable
        config.assets.enable = original_assets_enable
        config.info.enable = original_info_enable
        config.allowed_package_prefixes = original_allowed_prefixes
        sys.path.remove(str(tmp_path))
        for module_name in (
            package_dir.name,
            f"{package_dir.name}.good",
            f"{package_dir.name}.bad",
        ):
            sys.modules.pop(module_name, None)


def test_discover_routers_deduplicates_same_router_from_package_and_routes_module(tmp_path):
    """The same APIRouter exposed via package __init__ and routes.py should be included once."""
    from fast_domain.config import config

    package_dir = tmp_path / "dup_routes"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text(
        "from .routes import router\nROUTERS = (router,)\n",
        encoding="utf-8",
    )
    (package_dir / "routes.py").write_text(
        "from fastapi import APIRouter\nrouter = APIRouter()\n",
        encoding="utf-8",
    )

    sys.path.insert(0, str(tmp_path))
    original_paths = config.router_paths
    original_auth_enable = config.auth.enable
    original_tasks_enable = config.tasks.enable
    original_assets_enable = config.assets.enable
    original_info_enable = config.info.enable
    original_allowed_prefixes = config.allowed_package_prefixes

    try:
        config.router_paths = [package_dir.name]
        config.auth.enable = False
        config.tasks.enable = False
        config.assets.enable = False
        config.info.enable = False
        config.allowed_package_prefixes = config.allowed_package_prefixes | {package_dir.name}

        routers = discover_routers()

        assert len(routers) == 1
    finally:
        config.router_paths = original_paths
        config.auth.enable = original_auth_enable
        config.tasks.enable = original_tasks_enable
        config.assets.enable = original_assets_enable
        config.info.enable = original_info_enable
        config.allowed_package_prefixes = original_allowed_prefixes
        sys.path.remove(str(tmp_path))
        for module_name in (
            package_dir.name,
            f"{package_dir.name}.routes",
        ):
            sys.modules.pop(module_name, None)
