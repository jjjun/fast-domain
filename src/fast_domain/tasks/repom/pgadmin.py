"""pgAdmin credential operation tasks."""

from repom.postgres.credentials import rotate_pgadmin_credentials_cli

from fast_domain.invoke import task
from fast_domain.tasks.cli_helpers import ensure_at_most_one_option


@task
def rotate_password(
    c,
    new_password=None,
    new_password_stdin=False,
    allow_config_password=False,
    execute=False,
    recreate_volume=False,
    confirm_recreate_volume=False,
):
    """Rotate the pgAdmin password; password arguments are visible in argv."""

    ensure_at_most_one_option(
        new_password=new_password is not None,
        new_password_stdin=new_password_stdin,
        allow_config_password=allow_config_password,
    )
    if recreate_volume:
        print(
            "pgAdmin volume recreation affects pgAdmin UI state only; "
            "PostgreSQL data volume is not removed."
        )
    return rotate_pgadmin_credentials_cli(
        new_password=new_password,
        new_password_stdin=new_password_stdin,
        allow_config_password=allow_config_password,
        execute=execute,
        recreate_volume=recreate_volume,
        confirm_recreate_volume=confirm_recreate_volume,
    )
