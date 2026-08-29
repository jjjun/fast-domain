import os
from dataclasses import dataclass
from pathlib import Path


def apply_auth_rs256_config(config: dataclass) -> None:
    key_id = "fast_domain-dev-rs256-2026-05"
    key_dir = Path(config.data_path) / "secrets" / "auth"
    private_key_path = key_dir / f"{key_id}-private.pem"
    public_key_path = key_dir / f"{key_id}-public.pem"

    if not private_key_path.exists() or not public_key_path.exists():
        return

    config.auth.enable = True
    config.auth.algorithm = "RS256"
    config.auth.private_key = private_key_path.read_text(encoding="utf-8")
    config.auth.public_key = public_key_path.read_text(encoding="utf-8")
    config.auth.key_id = key_id
    config.auth.access_token_issuer = "fast_domain-api"
    config.auth.access_token_audience = "fast_domain-client"
    config.auth.jwks_enabled = True


def apply_auth_env_overrides(config: dataclass) -> None:
    """Apply auth runtime overrides from environment variables.

    ``secret_key`` is the HMAC secret for password-reset and verification
    tokens. It is required even under RS* JWT algorithms, where
    :func:`apply_auth_rs256_config` supplies the signing keys but not this
    secret. ``default_admin_password`` seeds the initial admin used by
    ``create-admin`` and the runtime E2E harness; it defaults to ``None`` and
    the literal ``admin123`` is rejected outright.

    Keep both values out of tracked files: supply them through the environment
    (``.env`` is gitignored) so each checkout has its own.
    """
    secret_key = os.getenv("FAST_DOMAIN_AUTH_SECRET_KEY")
    if secret_key:
        config.auth.secret_key = secret_key

    admin_password = os.getenv("FAST_DOMAIN_INITIAL_ADMIN_PASSWORD")
    if admin_password:
        config.auth.default_admin_password = admin_password
