"""API package for fast_domain.assets."""

from .routes import router

ROUTERS = (router,)

__all__ = ["ROUTERS", "router"]
