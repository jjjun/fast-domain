"""API package for fast_domain.assets."""

from .routes import media_router, router

ROUTERS = (router, media_router)

__all__ = ["ROUTERS", "router", "media_router"]
