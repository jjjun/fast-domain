"""pgAdmin credential operation tasks."""

from repom.postgres.credentials import (
    CredentialRotationResult,
    PgAdminCredentialRotationPlan,
    recreate_pgadmin_volume,
    rotate_pgadmin_password,
)

from fast_domain.invoke import task


def _print_rotation_result(result: CredentialRotationResult) -> None:
    action = "Dry-run" if result.dry_run else "Executed"
    print(f"{action} credential rotation plan:")
    for line in result.masked_output:
        print(line)


@task
def rotate_password(
    c,
    new_password=None,
    execute=False,
    recreate_volume=False,
    confirm_recreate_volume=False,
):
    """Rotate the pgAdmin administrator password through repom."""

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
