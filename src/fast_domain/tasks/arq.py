"""Compatibility bridge for Arq invoke tasks.

The task implementations live in ``fast_domain.arq.tasks.tasks``.
This module remains as the discovery entrypoint for ``fast_domain.tasks``.
"""

from fast_domain.arq.tasks import worker_start, worker_start_no_cron

__all__ = ["worker_start", "worker_start_no_cron"]
