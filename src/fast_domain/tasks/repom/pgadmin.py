"""pgAdmin credential operation tasks."""

from repom.config import config as repom_config
from repom.credentials import resolve_password
from repom.postgres.credentials import (
    CredentialRotationResult,
    PgAdminCredentialRotationPlan,
    recreate_pgadmin_volume,
    rotate_pgadmin_password,
)

from fast_domain.invoke import task
from fast_domain.tasks.cli_helpers import ensure_at_most_one_option


def _print_rotation_result(result: CredentialRotationResult) -> None:
    action = "Dry-run" if result.dry_run else "Executed"
    print(f"{action} credential rotation plan:")
    for line in result.masked_output:
        print(line)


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
        new_password = ""
    else:
        new_password = resolve_password(
            password=new_password,
            read_stdin=new_password_stdin,
            allow_config_password=allow_config_password,
            config_password=repom_config.pgadmin.password,
            prompt="New pgAdmin password: ",
            option_name="--new-password",
        )
    plan = PgAdminCredentialRotationPlan.from_config(new_password=new_password)
    if recreate_volume:
        print(
            "pgAdmin volume recreation affects pgAdmin UI state only; "
            "PostgreSQL data volume is not removed."
        )
        result = recreate_pgadmin_volume(
            plan,
            confirm=bool(execute and confirm_recreate_volume),
        )
    else:
        result = rotate_pgadmin_password(plan, dry_run=not execute)

    _print_rotation_result(result)
    return result
