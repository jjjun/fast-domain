"""Invoke tasks for auth bootstrap operations."""

from __future__ import annotations

from pathlib import Path

from fast_domain.auth.ops import (
    KeyPairResult,
    build_auth_status,
    default_auth_audience,
    default_auth_issuer,
    default_auth_key_dir,
    default_auth_key_id,
    default_auth_package_name,
    format_hook_config_call_snippet,
    format_hook_config_snippet,
    format_status_lines,
    run_auth_doctor,
)
from fast_domain.auth.ops import (
    generate_rs256_keypair as generate_rs256_keypair_files,
)
from fast_domain.auth.scripts.create_admin import create_admin_user_sync
from fast_domain.cli.formatting import format_diagnostic_lines, should_use_color
from fast_domain.invoke import task


@task
def create_admin(c, tenant=None):
    """Create the initial admin user from auth config defaults."""
    del c
    create_admin_user_sync(tenant=tenant)


@task
def status(c):
    """Show effective auth JWT settings without secret material."""
    del c
    from fast_domain.config import config

    for line in format_status_lines(build_auth_status(config)):
        print(line)


@task
def doctor(
    c,
    expected_issuer=None,
    expected_audience=None,
    base_url=None,
    no_color=False,
    strict=False,
):
    """Diagnose auth JWT settings and optional JWKS endpoint availability."""
    del c
    from fast_domain.config import config

    diagnostics = run_auth_doctor(
        config,
        expected_issuer=expected_issuer,
        expected_audience=expected_audience,
        base_url=base_url,
    )
    use_color = should_use_color(color=False if no_color else None)
    for line in format_diagnostic_lines(diagnostics, color=use_color):
        print(line)

    if strict and any(item.level == "fail" for item in diagnostics):
        raise SystemExit(1)


@task
def generate_rs256_keypair(
    c,
    out_dir=None,
    key_id=None,
    issuer=None,
    audience=None,
    force=False,
    key_size=2048,
):
    """Generate an RS256 key pair under data_path/secrets/auth by default."""
    del c
    from fast_domain.config import config

    target_dir = Path(out_dir) if out_dir else default_auth_key_dir(config)
    resolved_key_id = key_id or default_auth_key_id(config)
    resolved_issuer = issuer or default_auth_issuer(config)
    resolved_audience = audience or default_auth_audience(config)
    resolved_package_name = default_auth_package_name(config)
    existing_result = KeyPairResult(
        private_key_path=target_dir / f"{resolved_key_id}-private.pem",
        public_key_path=target_dir / f"{resolved_key_id}-public.pem",
        key_id=resolved_key_id,
    )

    existing = [
        path
        for path in (existing_result.private_key_path, existing_result.public_key_path)
        if path.exists()
    ]
    if existing and not force:
        names = ", ".join(path.name for path in existing)
        if len(existing) == 2:
            print("existing key pair found; no files were overwritten.")
            print(f"  key_id     : {existing_result.key_id}")
            print(f"  private_key: {existing_result.private_key_path}")
            print(f"  public_key : {existing_result.public_key_path}")
            print("")
            print("Use --force to overwrite these files, or --key-id to create another key pair.")
            print("")
            _print_hook_config_templates(
                existing_result,
                issuer=resolved_issuer,
                audience=resolved_audience,
                package_name=resolved_package_name,
                use_default_key_dir=out_dir is None,
            )
            return

        print(f"error: found a partial existing key pair: {names}")
        print("No files were overwritten.")
        print("Use --force to replace the partial key pair, or --key-id to create another key pair.")
        raise SystemExit(1)

    result = generate_rs256_keypair_files(
        out_dir=target_dir,
        key_id=resolved_key_id,
        force=force,
        key_size=key_size,
    )

    print("generated:")
    print(f"  key_id     : {result.key_id}")
    print(f"  private_key: {result.private_key_path}")
    print(f"  public_key : {result.public_key_path}")
    print("")
    _print_hook_config_templates(
        result,
        issuer=resolved_issuer,
        audience=resolved_audience,
        package_name=resolved_package_name,
        use_default_key_dir=out_dir is None,
    )


def _print_hook_config_templates(
    result: KeyPairResult,
    *,
    issuer: str,
    audience: str,
    package_name: str,
    use_default_key_dir: bool,
) -> None:
    print("Add this to config_hook.py:")
    print("")
    print("```:config_hook.py")
    for line in format_hook_config_snippet(
        result,
        issuer=issuer,
        audience=audience,
        use_default_key_dir=use_default_key_dir,
    ):
        print(line)
    print("")
    for line in format_hook_config_call_snippet(package_name=package_name):
        print(line)
    print("```")
