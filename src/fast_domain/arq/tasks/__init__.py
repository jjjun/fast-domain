"""Task package for fast_domain.arq."""

# Import submodules so package-based discovery can collect namespaced tasks
# without also exposing duplicate top-level tasks from this package root.
import fast_domain.arq.tasks.tasks  # noqa: F401

__all__: list[str] = []
