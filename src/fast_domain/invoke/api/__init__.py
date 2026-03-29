"""API package for fast_domain.invoke."""

from .routes import create_task_router, router

ROUTERS = (router,)

__all__ = ["ROUTERS", "create_task_router", "router"]
