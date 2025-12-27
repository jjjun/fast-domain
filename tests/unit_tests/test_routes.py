"""Unit tests for router discovery."""
import sys
from types import ModuleType

import pytest

from fast_domain.routes import (
    discover_routers,
    RouterDiscoveryError,
    _iter_configured_route_modules,
    _iter_router_attributes,
    _validate_router,
)
from fastapi import APIRouter


def test_discover_routers_empty():
    """Test discover_routers with no configured paths.

    Note: auth.enable=True の場合、fast_domain.auth が自動追加されるため、
    auth も無効化する必要があります。
    """
    from fast_domain.config import config

    original_paths = config.router_paths
    original_auth_enable = config.auth.enable
    try:
        config.router_paths = None
        config.auth.enable = False  # 認証ルーターの自動追加を防ぐ
        routers = discover_routers()
        assert routers == ()
    finally:
        config.router_paths = original_paths
        config.auth.enable = original_auth_enable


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


def test_iter_configured_route_modules_collects_import_failures(tmp_path, caplog):
    """Ensure import failures are logged with structured data and re-raised."""
    from fast_domain.config import config

    package_dir = tmp_path / "failing_routes"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text("", encoding="utf-8")
    (package_dir / "good.py").write_text(
        "from fastapi import APIRouter\nrouter = APIRouter()\n", encoding="utf-8"
    )
    (package_dir / "bad.py").write_text("raise ImportError('boom')\n", encoding="utf-8")

    sys.path.insert(0, str(tmp_path))
    original_paths = config.router_paths
    original_auth_enable = config.auth.enable

    try:
        config.router_paths = [package_dir.name]
        config.auth.enable = False
        caplog.set_level("ERROR", logger="fast_domain")

        with pytest.raises(RouterDiscoveryError) as excinfo:
            list(_iter_configured_route_modules())

        failures = excinfo.value.failures
        failed_targets = {failure.target for failure in failures}
        expected_failure = f"{package_dir.name}.bad"
        assert expected_failure in failed_targets
        failure_dicts = [failure.to_dict() for failure in failures]
        assert any(
            getattr(record, "router_discovery_failure", None) in failure_dicts
            for record in caplog.records
            if hasattr(record, "router_discovery_failure")
        )
    finally:
        config.router_paths = original_paths
        config.auth.enable = original_auth_enable
        sys.path.remove(str(tmp_path))
        for module_name in (
            package_dir.name,
            f"{package_dir.name}.good",
            f"{package_dir.name}.bad",
        ):
            sys.modules.pop(module_name, None)
