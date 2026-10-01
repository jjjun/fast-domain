import os
from dataclasses import dataclass

from fast_domain.auth.ops import apply_rs256_key_files


def apply_auth_rs256_config(config: dataclass) -> None:
    if not apply_rs256_key_files(config, key_id="fast_domain-dev-rs256-2026-05"):
        return

    config.auth.enable = True
    config.auth.access_token_issuer = "fast_domain-api"
    config.auth.access_token_audience = "fast_domain-client"
    config.auth.jwks_enabled = True


def apply_auth_env_overrides(config: dataclass) -> None:
    """Apply auth runtime overrides from environment variables.

    ``secret_key`` signs CSRF tokens and is required by the FastAPI Users
    manager base class. It also signs HS* JWTs, but is not used for JWT
    signing with RS* algorithms, where :func:`apply_auth_rs256_config` supplies
    the signing keys. ``default_admin_password`` seeds the initial admin used
    by ``create-admin`` and the runtime E2E harness; it defaults to ``None`` and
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
