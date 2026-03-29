"""Backward-compatible file route exports."""

from fast_domain.files.api.routes import ROUTERS, router, serve_uploaded_file, upload_file

__all__ = ["ROUTERS", "router", "serve_uploaded_file", "upload_file"]
