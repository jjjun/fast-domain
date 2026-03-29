"""Backward-compatible invoke route exports."""

from fast_domain.invoke.api.routes import create_task_router, router

__all__ = ["create_task_router", "router"]
