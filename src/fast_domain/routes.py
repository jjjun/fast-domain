"""Enhanced Router discovery utilities.

fast_domain パッケージ用のルーター自動発見機能。

このパッケージを他のプロジェクトから使用する場合、
CONFIG_HOOK 経由で router_paths を設定することで、
プロジェクト固有のルーター（src.routes など）を読み込めます。
"""
from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Iterator
from dataclasses import dataclass
from types import ModuleType
from typing import Any

from fastapi import APIRouter

from fast_domain.logging import get_logger

logger = get_logger(__name__)

RouterTuple = tuple[APIRouter, ...]


@dataclass(frozen=True)
class _RouterEntry:
    """Container for metadata about a discovered router."""

    router: APIRouter
    module: ModuleType
    attribute_name: str | None
    declared_position: int
    discovery_index: int


def discover_routers() -> RouterTuple:
    """Return all routers declared within routes packages.

    config.router_paths で指定されたパスからルーターを自動発見します。
    各サブモジュールは1回だけインポートされ、
    ``ROUTERS`` tuple または ``router`` 属性を検査します。
    """
    discovered: list[_RouterEntry] = []
    discovery_index = 0

    # 設定で指定されたルーターパスから読み込み
    for module in _iter_configured_route_modules():
        for declared_position, (attribute_name, router) in enumerate(
            _iter_router_attributes(module)
        ):
            discovered.append(
                _RouterEntry(
                    router=router,
                    module=module,
                    attribute_name=attribute_name,
                    declared_position=declared_position,
                    discovery_index=discovery_index,
                )
            )
            discovery_index += 1

    ordered_entries = sorted(discovered, key=_router_entry_sort_key)
    return tuple(entry.router for entry in ordered_entries)


def _iter_configured_route_modules() -> Iterator[ModuleType]:
    """Yield imported modules from configured router_paths.

    設定されたルーターパスからモジュールをインポートします。
    エラーが発生した場合は詳細なログを出力し、処理を継続します。
    """
    try:
        from fast_domain.config import config

        router_paths = config.get_router_paths()
        if not router_paths:
            logger.warning("No router paths configured in config.router_paths")
            return

        logger.info(f"Discovering routers from {len(router_paths)} path(s): {router_paths}")

        total_modules = 0
        total_routers = 0
        failed_packages = []
        failed_modules = []

        for package_name in router_paths:
            try:
                logger.debug(f"Processing package: {package_name}")
                routes_package = importlib.import_module(package_name)
                logger.debug(f"✓ Successfully imported package: {package_name}")

                package_prefix = f"{routes_package.__name__}."
                module_names = sorted(
                    name
                    for _, name, _ in pkgutil.walk_packages(
                        routes_package.__path__, prefix=package_prefix
                    )
                )

                if not module_names:
                    logger.warning(f"No modules found in package '{package_name}'")
                    continue

                logger.debug(f"Found {len(module_names)} module(s) in '{package_name}': {module_names}")

                for module_name in module_names:
                    try:
                        logger.debug(f"Importing module: {module_name}")
                        module = importlib.import_module(module_name)
                        total_modules += 1

                        # ルーター数をカウント（デバッグ用）
                        router_count = 0
                        if hasattr(module, "ROUTERS"):
                            routers = getattr(module, "ROUTERS")
                            if isinstance(routers, tuple):
                                router_count = len(routers)
                            else:
                                router_count = 1
                        elif hasattr(module, "router"):
                            router = getattr(module, "router")
                            if isinstance(router, APIRouter):
                                router_count = 1

                        total_routers += router_count

                        if router_count > 0:
                            logger.info(f"✓ Successfully imported '{module_name}' ({router_count} router(s))")
                        else:
                            logger.debug(f"Imported '{module_name}' but no routers found")

                        yield module

                    except ImportError as e:
                        logger.error(
                            f"✗ Failed to import module '{module_name}': {type(e).__name__}: {e}",
                            exc_info=True
                        )
                        failed_modules.append(module_name)
                        continue
                    except Exception as e:
                        logger.error(
                            f"✗ Unexpected error importing module '{module_name}': {type(e).__name__}: {e}",
                            exc_info=True
                        )
                        failed_modules.append(module_name)
                        continue

            except ImportError as e:
                logger.error(
                    f"✗ Failed to import package '{package_name}': {type(e).__name__}: {e}",
                    exc_info=True
                )
                failed_packages.append(package_name)
                continue
            except Exception as e:
                logger.error(
                    f"✗ Unexpected error processing package '{package_name}': {type(e).__name__}: {e}",
                    exc_info=True
                )
                failed_packages.append(package_name)
                continue

        # 最終結果をログ出力
        logger.info(
            f"Router discovery completed: {total_modules} module(s) imported, "
            f"{total_routers} router(s) found"
        )

        if failed_packages:
            logger.warning(f"Failed to import {len(failed_packages)} package(s): {failed_packages}")

        if failed_modules:
            logger.warning(f"Failed to import {len(failed_modules)} module(s): {failed_modules}")

    except Exception as e:
        logger.error(
            f"Unexpected error in _iter_configured_route_modules: {type(e).__name__}: {e}",
            exc_info=True
        )
        pass


def _iter_router_attributes(module: ModuleType) -> Iterator[tuple[str | None, APIRouter]]:
    """Yield router attributes exposed by a module."""
    if hasattr(module, "ROUTERS"):
        routers = getattr(module, "ROUTERS")
        for router in _normalise_router_collection(module, routers):
            yield _resolve_router_name(module, router), router
        return

    if hasattr(module, "router"):
        router = getattr(module, "router")
        _validate_router(module, router)
        yield "router", router


def _resolve_router_name(module: ModuleType, router: APIRouter) -> str | None:
    """Return the attribute name that references ``router`` within ``module``."""
    for attribute_name, value in vars(module).items():
        if value is router:
            return attribute_name
    return None


def _normalise_router_collection(module: ModuleType, routers: Any) -> RouterTuple:
    """Convert a declared router collection into a tuple."""
    if not isinstance(routers, tuple):
        try:
            routers = tuple(routers)
        except TypeError as exc:
            message = f"Module {module.__name__} declares ROUTERS that is not iterable"
            raise TypeError(message) from exc

    for router in routers:
        _validate_router(module, router)
    return routers


def _validate_router(module: ModuleType, router: Any) -> None:
    """Ensure the value retrieved from a module is an ``APIRouter`` instance."""
    if not isinstance(router, APIRouter):
        message = (
            "Module {module} must expose FastAPI APIRouter instances; "
            "received {router!r} instead"
        )
        raise TypeError(message.format(module=module.__name__, router=router))


def _router_entry_sort_key(entry: _RouterEntry) -> tuple[Any, ...]:
    """Return a compound sort key honouring explicit ordering metadata."""
    explicit_order = _extract_explicit_order(entry.router)
    if explicit_order is not None:
        return (0, explicit_order, entry.discovery_index)

    all_position = _resolve_all_position(entry.module, entry.attribute_name)
    if all_position is not None:
        return (1, all_position, entry.discovery_index)

    return (2, entry.declared_position, entry.discovery_index)


def _extract_explicit_order(router: APIRouter) -> Any | None:
    """Return an explicitly declared order or priority for a router if present."""
    for attribute in ("order", "priority"):
        if hasattr(router, attribute):
            value = getattr(router, attribute)
            if value is not None:
                return value
    return None


def _resolve_all_position(module: ModuleType, attribute_name: str | None) -> int | None:
    """Resolve a router's position from the module ``__all__`` declaration."""
    if attribute_name is None:
        return None

    exported = getattr(module, "__all__", None)
    if not exported:
        return None

    try:
        return list(exported).index(attribute_name)
    except ValueError:
        return None


__all__ = ["discover_routers"]
