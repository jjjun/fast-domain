"""Invoke tasks for auth bootstrap operations."""

from __future__ import annotations

from fast_domain.auth.scripts.create_admin import create_admin_user_sync
from fast_domain.invoke import task


@task
def create_admin(c):
    """Create the initial admin user from auth config defaults."""
    del c
    create_admin_user_sync()

