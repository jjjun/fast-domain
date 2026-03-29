"""API package for fast_domain.auth."""

from .routes import create_auth_router, router

ROUTERS = (router,)

__all__ = ["ROUTERS", "create_auth_router", "router"]
