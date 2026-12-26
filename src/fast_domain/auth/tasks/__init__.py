"""Task package for fast_domain.auth."""

import fast_domain.auth.tasks.auth  # noqa: F401
from fast_domain.auth.tasks.ops import create_admin, user_passwd

# Declared here so that the loader collects them from the package root as the
# root-level commands ``create-admin`` and ``user-passwd``. The task
# ``auth.create-admin`` in ``fast_domain.auth.tasks.auth`` is a different one.
for _task in (create_admin, user_passwd):
    _task.__fast_domain_declaring_module__ = __name__

__all__ = ["create_admin", "user_passwd"]
