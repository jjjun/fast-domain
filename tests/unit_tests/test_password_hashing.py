"""Tests for fast-domain password hashing helpers."""

import pytest
from pwdlib.exceptions import UnknownHashError

from fast_domain.auth.manager import get_password_helper

LEGACY_PASSWORD = "LegacyPassword123!"
LEGACY_PASSLIB_ARGON2_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$irG2tlaqdY6Rspay1hrj3A"
    "$Tf5ioheMbhXXv5UDc7iv4MHqSPE+XRRpLhKTD/CA2F4"
)
BCRYPT_HASH = "$2b$12$jUFZItIBYl4UJLB5upFtdexxTxm.r1tngif0I3nf3hyz3z3g1Ou/W"


class TestArgon2Hashing:
    """Tests for the default Argon2 password hashing path."""

    def test_argon2_hash_and_verify(self):
        password_helper = get_password_helper()

        password = "SecurePassword123!"
        hashed = password_helper.hash(password)

        assert hashed.startswith("$argon2")

        valid, updated_hash = password_helper.verify_and_update(password, hashed)
        assert valid is True
        assert updated_hash is None

        invalid, _ = password_helper.verify_and_update("WrongPassword", hashed)
        assert invalid is False

    def test_argon2_hash_format(self):
        password_helper = get_password_helper()
        hashed = password_helper.hash("test")

        assert hashed.startswith("$argon2")
        assert "$v=" in hashed
        assert "$m=" in hashed


class TestPasswordHashConfiguration:
    """Tests for the fixed Argon2id password hashing configuration."""

    def test_production_argon2_parameters(self, production_password_helper):
        hashed = production_password_helper.hash("test")

        assert hashed.startswith("$argon2id$v=19$m=65536,t=3,p=4$")

    def test_bcrypt_configuration_is_rejected(self):
        from fast_domain.config import AuthConfig

        with pytest.raises(TypeError, match="password_hash_scheme"):
            AuthConfig(password_hash_scheme="bcrypt")

    def test_bcrypt_hash_is_rejected(self):
        with pytest.raises(UnknownHashError):
            get_password_helper().verify_and_update(LEGACY_PASSWORD, BCRYPT_HASH)


class TestArgon2Compatibility:
    """Tests for existing Argon2 hashes."""

    def test_verifies_standard_argon2_hash(self):
        valid, _ = get_password_helper().verify_and_update(
            LEGACY_PASSWORD,
            LEGACY_PASSLIB_ARGON2_HASH,
        )

        assert valid is True
