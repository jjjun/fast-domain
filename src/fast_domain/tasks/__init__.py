"""Invoke tasks package for fast-domain."""

# Ensure submodules are imported so package-based discovery can collect tasks.
import fast_domain.tasks.repom  # noqa: F401
import fast_domain.tasks.task_logs  # noqa: F401
