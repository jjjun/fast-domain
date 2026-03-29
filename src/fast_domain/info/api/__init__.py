"""API package for fast_domain.info."""

from .routes import router

ROUTERS = (router,)

__all__ = ["ROUTERS", "router"]
