"""Task package for fast_domain.assets."""

# Import submodules so package-based discovery can collect namespaced tasks
# without also exposing duplicate top-level tasks from this package root.
import fast_domain.assets.tasks.assets  # noqa: F401

__all__: list[str] = []
