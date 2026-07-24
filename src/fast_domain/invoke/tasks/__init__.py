"""Task package for fast_domain.invoke."""

import fast_domain.invoke.tasks.tasks  # noqa: F401
from fast_domain.invoke.tasks.ops import create_admin, server, user_passwd

for _task in (create_admin, server, user_passwd):
    _task.__fast_domain_declaring_module__ = __name__

__all__ = ["create_admin", "server", "user_passwd"]
