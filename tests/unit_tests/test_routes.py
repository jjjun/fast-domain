"""Unit tests for router discovery."""

import sys
from types import ModuleType

import pytest
from fastapi import APIRouter

import fast_domain
from fast_domain.discovery import DiscoveryStrictError
from fast_domain.routes import (
    _iter_router_attributes,
    _validate_router,
    discover_routers,
)


@pytest.fixture
def bare_config(monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config, "router_paths", None)
    monkeypatch.setattr(config.auth, "enable", False)
    monkeypatch.setattr(config.tasks, "enable", False)
    monkeypatch.setattr(config.assets, "enable", False)
    monkeypatch.setattr(config.info, "enable", False)
    return config


def test_discover_routers_empty(bare_config):
    """Test discover_routers with no effective router paths."""
    assert discover_routers() == ()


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


def test_router_discovery_with_import_failures(tmp_path, caplog, bare_config, monkeypatch):
    """Ensure import failures are logged but do not block other routers."""
    package_dir = tmp_path / "failing_routes"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text("", encoding="utf-8")
    (package_dir / "good.py").write_text(
        "from fastapi import APIRouter\nrouter = APIRouter()\n",
        encoding="utf-8",
    )
    (package_dir / "bad.py").write_text("raise ImportError('boom')\n", encoding="utf-8")

    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(bare_config, "router_paths", [package_dir.name])
    monkeypatch.setattr(
        bare_config,
        "allowed_package_prefixes",
        bare_config.allowed_package_prefixes | {package_dir.name},
    )
    caplog.set_level("ERROR", logger="fast_domain")

    routers = discover_routers()

    assert len(routers) == 1
    assert any("Failed to import" in record.message for record in caplog.records)
    for module_name in (
        package_dir.name,
        f"{package_dir.name}.good",
        f"{package_dir.name}.bad",
    ):
        monkeypatch.delitem(sys.modules, module_name, raising=False)


def test_strict_router_discovery_fails_app_router_loading(
    tmp_path, bare_config, monkeypatch
):
    package_dir = tmp_path / "strict_routes"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text(
        "raise ImportError('broken router package')\n",
        encoding="utf-8",
    )

    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(bare_config, "router_paths", [package_dir.name])
    monkeypatch.setattr(bare_config, "discovery_strict", True)
    monkeypatch.setattr(
        bare_config,
        "allowed_package_prefixes",
        bare_config.allowed_package_prefixes | {package_dir.name},
    )
    monkeypatch.setattr(fast_domain, "_app", None)

    with pytest.raises(DiscoveryStrictError, match="broken router package") as exc_info:
        fast_domain.__getattr__("app")

    assert any(failure.target == package_dir.name for failure in exc_info.value.failures)
    monkeypatch.delitem(sys.modules, package_dir.name, raising=False)


def test_discover_routers_deduplicates_same_router_from_package_and_routes_module(
    tmp_path, bare_config, monkeypatch
):
    """The same APIRouter exposed via package __init__ and routes.py should be included once."""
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

    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(bare_config, "router_paths", [package_dir.name])
    monkeypatch.setattr(
        bare_config,
        "allowed_package_prefixes",
        bare_config.allowed_package_prefixes | {package_dir.name},
    )

    routers = discover_routers()

    assert len(routers) == 1
    for module_name in (package_dir.name, f"{package_dir.name}.routes"):
        monkeypatch.delitem(sys.modules, module_name, raising=False)


def test_discover_routers_respects_package_boundary(bare_config, monkeypatch):
    internal_module = ModuleType("pkg.api_internal")
    internal_module.__file__ = "pkg/api_internal.py"
    internal_module.router = APIRouter()

    monkeypatch.setitem(sys.modules, internal_module.__name__, internal_module)
    monkeypatch.setattr(bare_config, "router_paths", ["pkg.api"])
    monkeypatch.setattr(
        bare_config,
        "allowed_package_prefixes",
        bare_config.allowed_package_prefixes | {"pkg.api"},
    )
    monkeypatch.setattr("fast_domain.routes.import_from_packages", lambda **_kwargs: [])

    assert discover_routers() == ()
