"""PostgreSQL Docker and credential operation tasks."""

from repom.config import config as repom_config
from repom.credentials import resolve_password
from repom.postgres.credentials import (
    CredentialRotationResult,
    PostgresCredentialRotationPlan,
    rotate_postgres_credentials,
)
from repom.postgres.manage import generate as pg_generate
from repom.postgres.manage import remove as pg_remove
from repom.postgres.manage import start as pg_start
from repom.postgres.manage import stop as pg_stop

from fast_domain.invoke import task
from fast_domain.tasks.cli_helpers import ensure_at_most_one_option, parse_csv_values


def _print_rotation_result(result: CredentialRotationResult) -> None:
    action = "Dry-run" if result.dry_run else "Executed"
    print(f"{action} credential rotation plan:")
    for line in result.masked_output:
        print(line)


def _exec_generate(*, overwrite_secrets=False):
    """Generate PostgreSQL docker-compose files."""
    pg_generate(overwrite_secrets=overwrite_secrets)


@task
def generate(c, force_regenerate=False):
    """Generate PostgreSQL docker-compose files."""
    _exec_generate(overwrite_secrets=force_regenerate)


def _exec_start(*, overwrite_secrets=False):
    """Start the PostgreSQL Docker container."""
    pg_start(overwrite_secrets=overwrite_secrets)


@task
def start(c, force_regenerate=False):
    """Start the PostgreSQL Docker container."""
    _exec_start(overwrite_secrets=force_regenerate)


def _exec_stop():
    """Stop the PostgreSQL Docker container."""
    pg_stop()


@task
def stop(c):
    """Stop the PostgreSQL Docker container."""
    _exec_stop()


def _exec_remove():
    """Remove the PostgreSQL Docker container."""
    pg_remove()


@task
def remove(c):
    """Remove the PostgreSQL Docker container."""
    _exec_remove()


@task
def rotate_credentials(
    c,
    new_password=None,
    new_password_stdin=False,
    allow_config_password=False,
    current_user=None,
    current_password=None,
    current_password_stdin=False,
    new_user=None,
    databases=None,
    schemas=None,
    execute=False,
):
    """Rotate PostgreSQL credentials; password arguments are visible in argv."""

    ensure_at_most_one_option(
        new_password=new_password is not None,
        new_password_stdin=new_password_stdin,
        allow_config_password=allow_config_password,
    )
    ensure_at_most_one_option(
        current_password=current_password is not None,
        current_password_stdin=current_password_stdin,
    )
    password = resolve_password(
        password=new_password,
        read_stdin=new_password_stdin,
        allow_config_password=allow_config_password,
        config_password=repom_config.postgres.password,
        prompt="New PostgreSQL password: ",
        option_name="--new-password",
    )
    current_password = resolve_password(
        password=current_password,
        read_stdin=current_password_stdin,
        allow_config_password=True,
        config_password=repom_config.postgres.password,
        prompt="Current PostgreSQL password: ",
        option_name="--current-password",
    )

    database_values = parse_csv_values(databases)
    schema_values = parse_csv_values(schemas)
    plan = PostgresCredentialRotationPlan.from_config(
        current_user=current_user,
        current_password=current_password,
        new_password=password,
        new_user=new_user,
        databases=database_values or None,
        schemas=tuple(schema_values or ("public",)),
    )
    result = rotate_postgres_credentials(plan, dry_run=not execute)
    _print_rotation_result(result)
    return result


if __name__ == "__main__":
    pass
