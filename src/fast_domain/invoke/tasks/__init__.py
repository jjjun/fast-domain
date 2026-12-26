"""Task package for fast_domain.invoke."""

import fast_domain.invoke.tasks.tasks  # noqa: F401
from fast_domain.invoke.tasks.ops import server

server.__fast_domain_declaring_module__ = __name__

__all__ = ["server"]
