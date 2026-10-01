"""Redis Docker and credential operation tasks."""

from repom.redis.manage import rotate_redis_password_cli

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

    ensure_at_most_one_option(
        new_password=new_password is not None,
        new_password_stdin=new_password_stdin,
        allow_config_password=allow_config_password,
    )
    ensure_at_most_one_option(
        old_password=old_password is not None,
        old_password_stdin=old_password_stdin,
    )
    return rotate_redis_password_cli(
        new_password=new_password,
        new_password_stdin=new_password_stdin,
        allow_config_password=allow_config_password,
        old_password=old_password,
        old_password_stdin=old_password_stdin,
        execute=execute,
    )
