"""Tests for fast-domain password hashing helpers."""

import pytest

from fast_domain.auth.manager import build_password_helper_for_scheme


LEGACY_PASSWORD = "LegacyPassword123!"
LEGACY_PASSLIB_BCRYPT_HASH = (
    "$2b$12$jUFZItIBYl4UJLB5upFtdexxTxm.r1tngif0I3nf3hyz3z3g1Ou/W"
)
LEGACY_PASSLIB_ARGON2_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$irG2tlaqdY6Rspay1hrj3A"
    "$Tf5ioheMbhXXv5UDc7iv4MHqSPE+XRRpLhKTD/CA2F4"
)


class TestArgon2Hashing:
    """Tests for the default Argon2 password hashing path."""

    def test_argon2_hash_and_verify(self):
        password_helper = build_password_helper_for_scheme("argon2")

        password = "SecurePassword123!"
        hashed = password_helper.hash(password)

        assert hashed.startswith("$argon2")

        valid, updated_hash = password_helper.verify_and_update(password, hashed)
        assert valid is True
        assert updated_hash is None

        invalid, _ = password_helper.verify_and_update("WrongPassword", hashed)
        assert invalid is False

    def test_argon2_hash_format(self):
        password_helper = build_password_helper_for_scheme("argon2")
        hashed = password_helper.hash("test")

        assert hashed.startswith("$argon2")
        assert "$v=" in hashed
        assert "$m=" in hashed


class TestBcryptHashing:
    """Tests for the compatibility Bcrypt password hashing path."""

    def test_bcrypt_hash_and_verify(self):
        password_helper = build_password_helper_for_scheme("bcrypt")

        password = "SecurePassword123!"
        hashed = password_helper.hash(password)

        assert hashed.startswith("$2b$")

        valid, updated_hash = password_helper.verify_and_update(password, hashed)
        assert valid is True
        assert updated_hash is None

        invalid, _ = password_helper.verify_and_update("WrongPassword", hashed)
        assert invalid is False


class TestConfigBasedHashing:
    """Tests for config-based password hashing scheme selection."""

    def test_config_default_scheme_is_argon2(self):
        from fast_domain.config import AuthConfig

        auth_config = AuthConfig()
        assert auth_config.password_hash_scheme == "argon2"

    def test_config_can_set_bcrypt(self):
        from fast_domain.config import AuthConfig

        auth_config = AuthConfig(password_hash_scheme="bcrypt")
        assert auth_config.password_hash_scheme == "bcrypt"

    def test_create_helper_from_config_scheme(self):
        from fast_domain.config import AuthConfig

        argon2_config = AuthConfig(password_hash_scheme="argon2")
        argon2_helper = build_password_helper_for_scheme(argon2_config.password_hash_scheme)
        assert argon2_helper.hash("test").startswith("$argon2")

        bcrypt_config = AuthConfig(password_hash_scheme="bcrypt")
        bcrypt_helper = build_password_helper_for_scheme(bcrypt_config.password_hash_scheme)
        assert bcrypt_helper.hash("test").startswith("$2b$")

    def test_unknown_scheme_is_rejected(self):
        with pytest.raises(ValueError, match="password_hash_scheme"):
            build_password_helper_for_scheme("md5")


class TestLegacyHashCompatibility:
    """Tests for existing passlib-generated hashes after the pwdlib migration."""

    @pytest.mark.parametrize(
        "scheme,expected_prefix",
        [
            ("argon2", "$argon2"),
            ("bcrypt", "$2b$"),
        ],
    )
    def test_new_hash_uses_configured_primary_scheme(self, scheme, expected_prefix):
        password_helper = build_password_helper_for_scheme(scheme)

        assert password_helper.hash("SamePassword123!").startswith(expected_prefix)

    @pytest.mark.parametrize(
        "legacy_hash",
        [
            LEGACY_PASSLIB_ARGON2_HASH,
            LEGACY_PASSLIB_BCRYPT_HASH,
        ],
    )
    def test_argon2_mode_verifies_legacy_passlib_hashes(self, legacy_hash):
        password_helper = build_password_helper_for_scheme("argon2")

        valid, _ = password_helper.verify_and_update(LEGACY_PASSWORD, legacy_hash)
        assert valid is True

    @pytest.mark.parametrize(
        "legacy_hash",
        [
            LEGACY_PASSLIB_ARGON2_HASH,
            LEGACY_PASSLIB_BCRYPT_HASH,
        ],
    )
    def test_bcrypt_mode_verifies_legacy_passlib_hashes(self, legacy_hash):
        password_helper = build_password_helper_for_scheme("bcrypt")

        valid, _ = password_helper.verify_and_update(LEGACY_PASSWORD, legacy_hash)
        assert valid is True
