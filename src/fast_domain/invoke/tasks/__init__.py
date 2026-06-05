"""Task package for fast_domain.invoke."""

import fast_domain.invoke.tasks.tasks  # noqa: F401
from fast_domain.invoke.tasks.ops import create_admin, server, user_passwd

__all__ = ["create_admin", "server", "user_passwd"]
