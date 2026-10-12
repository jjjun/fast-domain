"""Helpers for auditing FastAPI routes in tests."""

from collections.abc import Callable, Iterator
from typing import Any

from fastapi import FastAPI
from fastapi.routing import APIRoute

from fast_domain.auth.mounts import ResolvedAuthMount


def _iter_dependency_calls(dependencies: list[Any]) -> Iterator[Callable[..., Any]]:
    for dependency in dependencies:
        if callable(dependency.call):
            yield dependency.call
        yield from _iter_dependency_calls(dependency.dependencies)


def iter_routes_with_dependencies(
    app: FastAPI,
) -> Iterator[tuple[APIRoute, set[str], list[Callable[..., Any]]]]:
    """Yield HTTP routes with their methods and flattened dependency calls."""
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue

        yield (
            route,
            set(route.methods or ()),
            list(_iter_dependency_calls(route.dependant.dependencies)),
        )


def tenant_mount_for_path(path: str) -> ResolvedAuthMount | None:
    """Return the configured auth mount that serves ``path``, if any."""
    from fast_domain.config import config

    return config.auth.resolve_mount_for_path(path)
