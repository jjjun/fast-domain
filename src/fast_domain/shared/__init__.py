"""Utilities for sharing FastAPI routers between applications."""
from __future__ import annotations

from typing import Iterable, Sequence

from fastapi import FastAPI
from fastapi.routing import APIRouter

from .file_delivery import router as file_delivery_router

DEFAULT_SHARED_ROUTERS: Sequence[APIRouter] = (file_delivery_router,)


def include_shared_routes(
    app: FastAPI, *, routers: Iterable[APIRouter] | None = None
) -> None:
    """Attach shared routers to the provided FastAPI application."""
    routers_to_include = DEFAULT_SHARED_ROUTERS if routers is None else tuple(routers)

    for router in routers_to_include:
        app.include_router(router)


__all__ = ["DEFAULT_SHARED_ROUTERS", "include_shared_routes"]
