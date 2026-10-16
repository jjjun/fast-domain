"""Operational helpers for auth JWT configuration and keys."""

from __future__ import annotations

from fast_domain.auth.ops.doctor import Diagnostic, format_diagnostics, run_auth_doctor
from fast_domain.auth.ops.keys import (
    KeyPairResult,
    apply_rs256_key_files,
    default_auth_key_dir,
    default_auth_key_id,
    default_key_paths,
    generate_rs256_keypair,
    get_public_key_fingerprint,
    resolve_or_create_token_secret,
)
from fast_domain.auth.ops.snippets import (
    format_hook_config_call_snippet,
    format_hook_config_snippet,
)
from fast_domain.auth.ops.status import (
    build_auth_status,
    default_auth_audience,
    default_auth_issuer,
    default_auth_package_name,
    format_status_lines,
)
from fast_domain.auth.ops.tenants import (
    TenantRenameCollisionError,
    TenantRenameResult,
    rename_tenant,
)

__all__ = [
    "Diagnostic",
    "KeyPairResult",
    "TenantRenameCollisionError",
    "TenantRenameResult",
    "apply_rs256_key_files",
    "build_auth_status",
    "default_auth_audience",
    "default_auth_issuer",
    "default_auth_key_dir",
    "default_auth_key_id",
    "default_auth_package_name",
    "default_key_paths",
    "format_diagnostics",
    "format_hook_config_call_snippet",
    "format_hook_config_snippet",
    "format_status_lines",
    "generate_rs256_keypair",
    "get_public_key_fingerprint",
    "rename_tenant",
    "resolve_or_create_token_secret",
    "run_auth_doctor",
]
