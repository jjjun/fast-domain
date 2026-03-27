"""Runtime info invoke task."""

from fast_domain.info.cli import display_info
from fast_domain.invoke import task


@task
def info(c):
    """Display fast-domain runtime information."""
    display_info()
