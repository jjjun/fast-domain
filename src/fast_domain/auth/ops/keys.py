"""RS256 key generation, key-file application, and token secret bootstrap."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt import PyJWTError

from fast_domain.auth.jwt import public_key_to_jwk


@dataclass(frozen=True)
class KeyPairResult:
    private_key_path: Path
    public_key_path: Path
    key_id: str


def default_auth_key_dir(config: Any) -> Path:
    return _auth_key_dir_from_data_path(config.data_path)


def default_key_paths(data_path: Any, key_id: str) -> tuple[Path, Path]:
    """Return the (private_key_path, public_key_path) pair fast-domain owns.

    This is the single owner of the `{key_id}-private.pem` / `{key_id}-public.pem`
    layout under `data_path/secrets/auth`; `generate_rs256_keypair` builds the
    same pair through :func:`_key_file_paths`.
    """
    return _key_file_paths(_auth_key_dir_from_data_path(data_path), key_id)


def _auth_key_dir_from_data_path(data_path: Any) -> Path:
    if not data_path:
        raise ValueError("data_path is not configured")
    return Path(data_path) / "secrets" / "auth"


def _key_file_paths(key_dir: Path, key_id: str) -> tuple[Path, Path]:
    return key_dir / f"{key_id}-private.pem", key_dir / f"{key_id}-public.pem"


def default_auth_key_id(config: Any, *, now: datetime | None = None) -> str:
    timestamp = now or datetime.now(timezone.utc)
    project_name = _project_name(config)
    exec_env = getattr(config, "exec_env", None) or "dev"
    return (
        f"{_key_id_segment(project_name)}-"
        f"{_key_id_segment(exec_env)}-"
        f"rs256-{timestamp:%Y-%m}"
    )


def get_public_key_fingerprint(public_key: str | None) -> str | None:
    if not public_key:
        return None

    try:
        jwk = public_key_to_jwk(public_key, algorithm="RS256", key_id=None)
    except (PyJWTError, ValueError, TypeError):
        return None

    material = json.dumps(
        {"kty": jwk.get("kty"), "n": jwk.get("n"), "e": jwk.get("e")},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def generate_rs256_keypair(
    *,
    out_dir: Path,
    key_id: str | None = None,
    force: bool = False,
    key_size: int = 2048,
) -> KeyPairResult:
    resolved_key_id = key_id or f"auth-rs256-{datetime.now(timezone.utc):%Y-%m}"
    private_key_path, public_key_path = _key_file_paths(out_dir, resolved_key_id)

    existing = [path for path in (private_key_path, public_key_path) if path.exists()]
    if existing and not force:
        names = ", ".join(path.name for path in existing)
        raise FileExistsError(f"Refusing to overwrite existing key file(s): {names}")

    _ensure_restricted_key_dir(out_dir)
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=key_size)
    private_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    private_open_flags = os.O_CREAT | os.O_WRONLY | (os.O_TRUNC if force else os.O_EXCL)
    private_fd = os.open(private_key_path, private_open_flags, 0o600)
    if os.name != "nt":
        # `mode` above only applies when O_CREAT creates a new file; force=True
        # overwriting a pre-existing (possibly loosely-permissioned) file would
        # otherwise keep the old mode bits.
        os.fchmod(private_fd, 0o600)
    with os.fdopen(private_fd, "wb") as handle:
        handle.write(private_bytes)

    public_open_flags = os.O_CREAT | os.O_WRONLY | (os.O_TRUNC if force else os.O_EXCL)
    public_fd = os.open(public_key_path, public_open_flags, 0o644)
    if os.name != "nt":
        # As above, reset permissions when force=True overwrites an existing file.
        os.fchmod(public_fd, 0o644)
    with os.fdopen(public_fd, "wb") as handle:
        handle.write(public_bytes)

    return KeyPairResult(
        private_key_path=private_key_path,
        public_key_path=public_key_path,
        key_id=resolved_key_id,
    )


def apply_rs256_key_files(
    config: Any,
    *,
    key_id: str | None = None,
    key_dir: str | Path | None = None,
) -> bool:
    """Load the RS256 key pair fast-domain generated into `config.auth`.

    Sets `private_key` / `public_key` / `key_id` / `algorithm` and returns
    True when both files were found. Returns False and leaves `config`
    untouched when either file is missing, so the caller can decide how to
    handle absence. Project-specific policy (issuer, audience, expiry, JWKS
    path/cache-control, cookie mode) is not this function's concern.
    """
    resolved_key_id = key_id or default_auth_key_id(config)
    resolved_key_dir = Path(key_dir) if key_dir is not None else default_auth_key_dir(config)
    private_key_path, public_key_path = _key_file_paths(resolved_key_dir, resolved_key_id)

    if not private_key_path.exists() or not public_key_path.exists():
        return False

    config.auth.private_key = private_key_path.read_text(encoding="utf-8")
    config.auth.public_key = public_key_path.read_text(encoding="utf-8")
    config.auth.key_id = resolved_key_id
    config.auth.algorithm = "RS256"
    return True


def resolve_or_create_token_secret(
    data_path: Any,
    *,
    env_var: str | None = None,
    create: bool = True,
) -> str | None:
    """Resolve the stable secret used for CSRF signing and required by
    the manager base class.

    Prefers `env_var` when set and non-empty, then an existing
    `data_path/secrets/auth/token-secret.key`, then generates and persists a
    new one unless ``create`` is False. The file is created with
    `os.open(path, os.O_CREAT | os.O_EXCL | ...)`
    so a concurrent creator loses the race safely; the loser re-reads the
    winner's file instead of overwriting it. Under HS* algorithms it also signs
    JWTs; RS* JWTs use the configured private key. The file is created with mode
    0600 on POSIX.
    """
    if env_var:
        env_value = os.environ.get(env_var)
        if env_value:
            return env_value

    if not data_path and not create:
        return None

    secret_path = _auth_key_dir_from_data_path(data_path) / "token-secret.key"
    if create:
        _ensure_restricted_key_dir(secret_path.parent)

    if secret_path.exists():
        existing_secret = secret_path.read_text(encoding="utf-8").strip()
        if existing_secret or create:
            return existing_secret
        return None

    if not create:
        return None

    secret = secrets.token_urlsafe(64)
    try:
        fd = os.open(secret_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return secret_path.read_text(encoding="utf-8").strip()

    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(secret)
    return secret


def _ensure_restricted_key_dir(path: Path) -> None:
    """Create `path` (and parents) so it is not group/other-traversable.

    `Path.mkdir(mode=...)` only applies the mode to directories it actually
    creates, so an already-existing directory is chmod'd explicitly to close
    the same gap (e.g. a leftover 0755 dir from before this fix).
    """
    if path.is_dir():
        if os.name != "nt":
            path.chmod(stat.S_IRWXU)
        return
    path.mkdir(parents=True, exist_ok=True, mode=0o700)


def _key_id_segment(value: Any) -> str:
    segment = re.sub(r"[^A-Za-z0-9_-]+", "-", str(value).strip().lower())
    segment = re.sub(r"-{2,}", "-", segment).strip("-_")
    return segment or "auth"


def _project_name(config: Any) -> str:
    return (
        getattr(config, "project_name", None)
        or getattr(config, "package_name", None)
        or "auth"
    )
