"""``config_hook.py`` snippet formatting for generated RS256 key pairs."""

from __future__ import annotations

from fast_domain.auth.ops.keys import KeyPairResult


def format_hook_config_snippet(
    result: KeyPairResult,
    *,
    issuer: str | None,
    audience: str | None,
    use_default_key_dir: bool = True,
) -> list[str]:
    key_dir_arg = (
        ""
        if use_default_key_dir
        else f', key_dir="{result.private_key_path.parent.as_posix()}"'
    )
    return [
        "from fast_domain.auth.ops import apply_rs256_key_files",
        "",
        "def apply_auth_rs256_config(config):",
        f'    if not apply_rs256_key_files(config, key_id="{result.key_id}"{key_dir_arg}):',
        "        return",
        "",
        "    config.auth.enable = True",
        f'    config.auth.access_token_issuer = "{issuer}"',
        f'    config.auth.access_token_audience = "{audience}"',
        "    config.auth.jwks_enabled = True",
    ]


def format_hook_config_call_snippet(*, package_name: str) -> list[str]:
    return [
        "def hook_config(config):",
        "    ...",
        f'    if config.package_name == "{package_name}":',
        "        apply_auth_rs256_config(config)",
        "    return config",
    ]
