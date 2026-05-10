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
