"""Arq cron metadata を持つ invoke task fixture."""

from fast_domain.invoke import task


@task(track=True, arq_cron={"hour": 3, "minute": 15})
def nightly_cleanup(c):
    """Nightly cleanup task."""
    print("nightly cleanup")
