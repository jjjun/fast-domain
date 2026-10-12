"""Namespaced Invoke tasks for fast_domain.assets."""

# Import submodules so package-based discovery registers namespaced task modules.
import fast_domain.assets.tasks.assets.lifecycle  # noqa: F401
import fast_domain.assets.tasks.assets.link  # noqa: F401
import fast_domain.assets.tasks.assets.verification  # noqa: F401
import fast_domain.assets.tasks.assets.youtube  # noqa: F401
from fast_domain.assets.tasks.assets.lifecycle import purge as _purge
from fast_domain.assets.tasks.assets.lifecycle import restore as _restore
from fast_domain.assets.tasks.assets.retry import (
    abandon_exhausted as _abandon_exhausted,
)
from fast_domain.assets.tasks.assets.retry import (
    reinstate_abandoned as _reinstate_abandoned,
)
from fast_domain.assets.tasks.assets.retry import retry_backlog as _retry_backlog
from fast_domain.assets.tasks.assets.verification import verify as _verify
from fast_domain.assets.tasks.assets.verification import verify_failed as _verify_failed
from fast_domain.invoke import task

purge = task(track=True, api_enabled=True, arq_cron={"hour": 19, "minute": 15})(_purge)
restore = task(track=True, api_enabled=True)(_restore)
verify = task(track=True, api_enabled=True, arq_cron={"hour": 19, "minute": 0})(_verify)
verify_failed = task(track=True, arq_cron={"hour": 19, "minute": 0})(_verify_failed)

for _task in (purge, restore, verify, verify_failed):
    _task.__fast_domain_declaring_module__ = __name__

retry_backlog = task(
    track=True,
    help={"kind": "Optional comma-separated retryable kind filter."},
)(_retry_backlog)
abandon_exhausted = task(
    track=True,
    help={
        "kind": "Optional comma-separated retryable kind filter.",
        "reason": "Abandonment reason (default: retry_exhausted).",
        "execute": "Write disabled fields; otherwise this task is a dry run.",
    },
)(_abandon_exhausted)
reinstate_abandoned = task(
    track=True,
    help={
        "kind": "Optional comma-separated retryable kind filter.",
        "include_permanent": "Also reinstate YouTube downloads disabled as permanent.",
        "execute": "Clear disabled fields; otherwise this task is a dry run.",
    },
)(_reinstate_abandoned)

for _task in (retry_backlog, abandon_exhausted, reinstate_abandoned):
    _task.__fast_domain_declaring_module__ = __name__

__all__: list[str] = []
