"""Redis Docker and credential operation tasks."""

import sys

from repom.config import config as repom_config
from repom.credentials import resolve_password

from fast_domain.invoke import task
from fast_domain.tasks.cli_helpers import ensure_at_most_one_option


@task
def generate(c, force_regenerate=False):
    """Generate Redis docker-compose and config files."""
    from repom.redis.manage import generate

    generate(overwrite_secrets=force_regenerate)


@task
def start(c, force_regenerate=False):
    """Start Redis with Docker."""
    from repom.redis.manage import start

    start(overwrite_secrets=force_regenerate)


@task
def stop(c):
    """Stop the Redis Docker container."""
    from repom.redis.manage import stop

    stop()


@task
def remove(c):
    """Remove the Redis Docker container."""
    from repom.redis.manage import remove

    remove()


@task
def rotate_password(
    c,
    new_password=None,
    new_password_stdin=False,
    allow_config_password=False,
    old_password=None,
    old_password_stdin=False,
    execute=False,
):
    """Rotate the Redis password; password arguments are visible in argv."""
    from repom.redis.manage import rotate_password as repom_rotate_password

    ensure_at_most_one_option(
        new_password=new_password is not None,
        new_password_stdin=new_password_stdin,
        allow_config_password=allow_config_password,
    )
    ensure_at_most_one_option(
        old_password=old_password is not None,
        old_password_stdin=old_password_stdin,
    )
    new_password = resolve_password(
        password=new_password,
        read_stdin=new_password_stdin,
        allow_config_password=allow_config_password,
        config_password=repom_config.redis.password,
        prompt="New Redis password: ",
        option_name="--new-password",
    )
    if old_password_stdin:
        old_password = resolve_password(
            password=None,
            read_stdin=True,
            prompt="Current Redis password: ",
            option_name="--old-password",
            allow_empty=True,
        )
    elif old_password is None:
        if execute and not sys.stdin.isatty():
            raise ValueError(
                "--execute without a TTY requires --old-password or "
                "--old-password-stdin"
            )
        if sys.stdin.isatty():
            old_password = resolve_password(
                password=None,
                read_stdin=False,
                prompt="Current Redis password: ",
                option_name="--old-password",
                allow_empty=True,
            )

    return repom_rotate_password(
        new_password=new_password,
        old_password=old_password or None,
        dry_run=not execute,
    )
