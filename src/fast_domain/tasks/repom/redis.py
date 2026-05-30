"""Redis Docker and credential operation tasks."""

from fast_domain.invoke import task


@task
def generate(c):
    """Generate Redis docker-compose and config files."""
    from repom.redis.manage import generate

    generate()


@task
def start(c):
    """Start Redis with Docker."""
    from repom.redis.manage import start

    start()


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
def rotate_password(c, new_password=None, old_password=None, execute=False):
    """Rotate the Redis password through repom's runtime helper."""
    from repom.redis.manage import rotate_password as repom_rotate_password

    return repom_rotate_password(
        new_password=new_password,
        old_password=old_password,
        dry_run=not execute,
    )
