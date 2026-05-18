"""Enhanced Router discovery utilities.

fast_domain パッケージ用のルーター自動発見機能。

このパッケージを他のプロジェクトから使用する場合、
CONFIG_HOOK 経由で router_paths を設定することで、
プロジェクト固有のルーター（src.routes など）を読み込めます。
"""
from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass
from types import ModuleType
from typing import Any, Callable, Iterator

from basekit.logging import get_logger
from fastapi import APIRouter
from repom._.discovery import import_from_packages

from fast_domain.config import config

logger = get_logger(
    __name__.removeprefix("fast_domain."),
    logger_name="fast_domain",
    log_file_path=config.log_file_path,
    sqlalchemy_echo=getattr(config, "enable_sqlalchemy_echo", False),
    sqlalchemy_echo_level=getattr(config, "sqlalchemy_echo_level", "INFO"),
)

RouterTuple = tuple[APIRouter, ...]
RouterFactory = Callable[[], APIRouter]
RouterDeclaration = APIRouter | RouterFactory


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
    repom の discovery インフラを使用してパッケージをインポートし、
    各モジュールから ``ROUTERS`` tuple または ``router`` 属性を検査します。
    """
    router_paths = config.get_router_paths()
    if not router_paths:
        logger.warning("No router paths configured in config.router_paths")
        return tuple()

    logger.info(f"Discovering routers from {len(router_paths)} path(s): {router_paths}")

    # repom の discovery を使用してパッケージをインポート
    failures = import_from_packages(
        package_names=router_paths,
        allowed_prefixes=config.allowed_package_prefixes,  # config から動的に取得
        fail_on_error=False  # エラーはログ出力のみ
    )

    # 失敗をログ出力
    if failures:
        for f in failures:
            logger.error(
                f"✗ Failed to import {f.target_type} '{f.target}': {f.exception_type}: {f.message}",
                extra={"router_discovery_failure": f.to_dict()},
            )

    # インポートされたモジュールから router を収集
    discovered: list[_RouterEntry] = []
    discovery_index = 0

    # sys.modules からインポート済みのモジュールを取得
    for package_name in router_paths:
        for module_name in list(sys.modules.keys()):
            if not module_name.startswith(package_name):
                continue

            module = sys.modules[module_name]
            if not hasattr(module, '__file__'):
                continue  # ビルトインモジュールはスキップ

            # モジュールから router を抽出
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

    # 同一 APIRouter が package __init__ と routes module の両方から
    # 発見されることがあるため、インスタンス単位で重複排除する。
    unique_discovered: list[_RouterEntry] = []
    seen_router_ids: set[int] = set()
    for entry in discovered:
        router_id = id(entry.router)
        if router_id in seen_router_ids:
            continue
        seen_router_ids.add(router_id)
        unique_discovered.append(entry)

    # ルーターをソート
    ordered_entries = sorted(unique_discovered, key=_router_entry_sort_key)

    logger.info(
        f"Router discovery completed: {len(ordered_entries)} router(s) found"
    )

    return tuple(entry.router for entry in ordered_entries)


# _iter_configured_route_modules() は削除（repom の import_from_packages を使用）


def _iter_router_attributes(module: ModuleType) -> Iterator[tuple[str | None, APIRouter]]:
    """Yield router attributes exposed by a module."""
    if hasattr(module, "ROUTERS"):
        routers = getattr(module, "ROUTERS")
        for router in _normalise_router_collection(module, routers):
            yield _resolve_router_name(module, router), router
        return

    if hasattr(module, "router"):
        router = getattr(module, "router")
        yield "router", _resolve_router_declaration(module, router)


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

    return tuple(_resolve_router_declaration(module, router) for router in routers)


def _resolve_router_declaration(module: ModuleType, router: RouterDeclaration) -> APIRouter:
    """Resolve an APIRouter or a zero-argument APIRouter factory."""
    if callable(router) and not isinstance(router, APIRouter):
        router = router()
    _validate_router(module, router)
    return router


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
