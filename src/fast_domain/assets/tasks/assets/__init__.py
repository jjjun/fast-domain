"""Namespaced Invoke tasks for fast_domain.assets."""

from fast_domain.assets.tasks.assets.lifecycle import purge as _purge
from fast_domain.assets.tasks.assets.lifecycle import restore as _restore
from fast_domain.assets.tasks.assets.verification import verify as _verify
from fast_domain.assets.tasks.assets.verification import verify_failed as _verify_failed
from fast_domain.assets.tasks.assets.verification import verify_stale as _verify_stale
from fast_domain.invoke import task

# Import submodules so package-based discovery registers namespaced task modules.
import fast_domain.assets.tasks.assets.lifecycle  # noqa: F401
import fast_domain.assets.tasks.assets.link  # noqa: F401
import fast_domain.assets.tasks.assets.verification  # noqa: F401
import fast_domain.assets.tasks.assets.youtube  # noqa: F401

purge = task(track=True, api_enabled=True, arq_cron={"hour": 12, "minute": 4})(_purge)
restore = task(track=True, api_enabled=True)(_restore)
verify = task(track=True, api_enabled=True)(_verify)
verify_failed = task(track=True, arq_cron={"hour": {0, 6, 12, 18}, "minute": 0})(_verify_failed)
verify_stale = task(track=True, arq_cron={"hour": 3, "minute": 30})(_verify_stale)

__all__: list[str] = []
