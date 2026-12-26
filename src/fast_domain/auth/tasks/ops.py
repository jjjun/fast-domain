"""Root-level operator commands of the auth task package."""

from __future__ import annotations

from invoke import Exit

from fast_domain.invoke import task

# The package root re-exports these tasks so they appear as root-level invoke
# commands. Skip collecting this module directly to avoid duplicate ops.* names.
__fast_domain_skip_task_collection__ = True


def _raise_for_exit_code(code: int) -> None:
    if code != 0:
        raise Exit(code=code)


@task(
    name="create-admin",
    help={
        "email": "Admin email (prompted if omitted)",
        "password": "Admin password (prompted via getpass if omitted)",
        "display-name": "Optional display name",
    },
)
def create_admin(c, email=None, password=None, display_name=None):
    """Create an admin user interactively."""
    from fast_domain.auth.scripts.create_admin import main as cli_main

    argv: list[str] = []
    if email:
        argv.extend(["--email", email])
    if password:
        argv.extend(["--password", password])
    if display_name:
        argv.extend(["--display-name", display_name])

    _raise_for_exit_code(cli_main(argv))


@task(
    name="user-passwd",
    help={"email": "Target user email"},
)
def user_passwd(c, email=None):
    """Reset a user's password interactively."""
    from fast_domain.auth.scripts.user_passwd import main as cli_main

    if not email:
        print("Error: email is required")
        raise Exit(code=1)

    _raise_for_exit_code(cli_main(["--email", email]))
