"""Enhanced Router discovery utilities.

fast_domain パッケージ用のルーター自動発見機能。

このパッケージを他のプロジェクトから使用する場合、
CONFIG_HOOK 経由で router_paths を設定することで、
プロジェクト固有のルーター（src.routes など）を読み込めます。
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from types import ModuleType
from typing import Any, Callable, Iterator

from basekit.discovery import import_from_packages
from fastapi import APIRouter

from fast_domain import get_fast_domain_logger
from fast_domain.config import config
from fast_domain.discovery import DiscoveryStrictError, split_prefix_violations

logger = get_fast_domain_logger(__name__)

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

    # allowed_package_prefixes の範囲外は basekit が ValueError で中断するため、
    # 先に失敗として切り出して他の package の発見を続ける
    importable_paths, failures = split_prefix_violations(
        router_paths, config.allowed_package_prefixes
    )

    # repom の discovery を使用してパッケージをインポート
    failures.extend(
        import_from_packages(
            package_names=importable_paths,
            allowed_prefixes=config.allowed_package_prefixes,  # config から動的に取得
            fail_on_error=False  # エラーはログ出力のみ
        )
    )

    # 失敗をログ出力
    if failures:
        if config.discovery_strict:
            raise DiscoveryStrictError(failures)
        for f in failures:
            logger.error(
                f"[NG] Failed to import {f.target_type} '{f.target}': {f.exception_type}: {f.message}",
                extra={"router_discovery_failure": f.to_dict()},
            )

    # インポートされたモジュールから router を収集
    discovered: list[_RouterEntry] = []
    discovery_index = 0

    # sys.modules からインポート済みのモジュールを取得
    # (許可されていない package は、既にインポート済みでも収集しない)
    for package_name in importable_paths:
        for module_name in list(sys.modules.keys()):
            if module_name != package_name and not module_name.startswith(package_name + "."):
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

    if failures and not ordered_entries:
        logger.error(
            "No routers were registered because router discovery failed for: "
            f"{', '.join(f.target for f in failures)}"
        )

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
