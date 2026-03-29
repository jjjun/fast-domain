"""Backward-compatible auth route exports."""

from fast_domain.auth.api.routes import create_auth_router, router

__all__ = ["create_auth_router", "router"]
