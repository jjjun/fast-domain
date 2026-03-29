"""API package for fast_domain.files."""

from .routes import ROUTERS, router, serve_uploaded_file, upload_file

__all__ = ["ROUTERS", "router", "serve_uploaded_file", "upload_file"]
