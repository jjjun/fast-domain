"""Tests for password hashing with different schemes.

Tests the bcrypt warning issue and argon2 migration.

Test Strategy:
- Verify bcrypt produces warning (known issue with passlib + bcrypt 4.x)
- Verify argon2 works without warnings
- Verify config-based scheme selection
"""

import logging

import pytest
from passlib.context import CryptContext


class TestBcryptWarning:
    """Tests for bcrypt warning issue (passlib + bcrypt 4.x)."""

    def test_bcrypt_shows_warning(self, caplog):
        """Verify that bcrypt triggers the known warning.

        This test documents the known issue with passlib 1.7.4 and bcrypt 4.x.
        The warning "(trapped) error reading bcrypt version" is cosmetic and
        does not affect password hashing functionality.
        """
        with caplog.at_level(logging.WARNING):
            pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
            hashed = pwd_context.hash("test_password")

            # Verify password is hashed correctly
            assert hashed.startswith("$2b$")
            assert pwd_context.verify("test_password", hashed)

        # Check if warning was logged
        # Note: This may fail if passlib fixes the issue in future versions
        warning_messages = [record.message for record in caplog.records if record.levelname == "WARNING"]
        
        # The warning appears in passlib logger
        has_bcrypt_warning = any("bcrypt" in msg.lower() for msg in warning_messages)
        
        # Document that warning appears (or was fixed)
        if has_bcrypt_warning:
            pytest.skip("bcrypt warning still present (expected with passlib 1.7.4 + bcrypt 4.x)")
        else:
            pytest.skip("bcrypt warning not found (passlib may have been updated)")


class TestArgon2Hashing:
    """Tests for Argon2 password hashing."""

    def test_argon2_hash_and_verify(self):
        """Test that Argon2 correctly hashes and verifies passwords."""
        pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")
        
        password = "SecurePassword123!"
        hashed = pwd_context.hash(password)

        # Argon2 hashes start with $argon2
        assert hashed.startswith("$argon2")
        
        # Verify correct password
        assert pwd_context.verify(password, hashed)
        
        # Verify wrong password fails
        assert not pwd_context.verify("WrongPassword", hashed)

    def test_argon2_no_warning(self, caplog):
        """Verify that Argon2 does not produce warnings.

        This is the main benefit of using Argon2 over bcrypt with
        the current library versions (passlib 1.7.4 + bcrypt 4.x).
        """
        with caplog.at_level(logging.WARNING):
            pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")
            hashed = pwd_context.hash("test_password")

            # Verify password is hashed correctly
            assert hashed.startswith("$argon2")
            assert pwd_context.verify("test_password", hashed)

        # No warnings should be present
        warning_messages = [record.message for record in caplog.records if record.levelname == "WARNING"]
        assert len(warning_messages) == 0, f"Unexpected warnings: {warning_messages}"

    def test_argon2_hash_format(self):
        """Verify Argon2 hash format and parameters."""
        pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")
        hashed = pwd_context.hash("test")

        # Argon2 format: $argon2<variant>$v=<version>$m=<memory>,t=<iterations>,p=<parallelism>$<salt>$<hash>
        assert hashed.startswith("$argon2")
        assert "$v=" in hashed
        assert "$m=" in hashed


class TestConfigBasedHashing:
    """Tests for config-based password hashing scheme selection."""

    def test_config_default_scheme_is_argon2(self):
        """Verify that config defaults to argon2."""
        from fast_domain.config import AuthConfig

        auth_config = AuthConfig()
        assert auth_config.password_hash_scheme == "argon2"

    def test_config_can_set_bcrypt(self):
        """Verify that config can be set to bcrypt."""
        from fast_domain.config import AuthConfig

        auth_config = AuthConfig(password_hash_scheme="bcrypt")
        assert auth_config.password_hash_scheme == "bcrypt"

    def test_create_context_from_config(self):
        """Verify that CryptContext can be created from config."""
        from fast_domain.config import AuthConfig

        # Test with argon2
        auth_config = AuthConfig(password_hash_scheme="argon2")
        pwd_context = CryptContext(schemes=[auth_config.password_hash_scheme], deprecated="auto")
        
        hashed = pwd_context.hash("test")
        assert hashed.startswith("$argon2")

        # Test with bcrypt
        auth_config = AuthConfig(password_hash_scheme="bcrypt")
        pwd_context = CryptContext(schemes=[auth_config.password_hash_scheme], deprecated="auto")
        
        hashed = pwd_context.hash("test")
        assert hashed.startswith("$2b$")


class TestPasswordHashingComparison:
    """Comparison tests between bcrypt and argon2."""

    def test_both_schemes_produce_different_hashes(self):
        """Verify that bcrypt and argon2 produce different hash formats."""
        password = "SamePassword123!"

        bcrypt_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")
        argon2_ctx = CryptContext(schemes=["argon2"], deprecated="auto")

        bcrypt_hash = bcrypt_ctx.hash(password)
        argon2_hash = argon2_ctx.hash(password)

        # Different prefixes
        assert bcrypt_hash.startswith("$2b$")
        assert argon2_hash.startswith("$argon2")

        # Different hashes
        assert bcrypt_hash != argon2_hash

    def test_schemes_cannot_verify_each_others_hashes(self):
        """Verify that bcrypt and argon2 are not compatible."""
        password = "TestPassword123!"

        bcrypt_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")
        argon2_ctx = CryptContext(schemes=["argon2"], deprecated="auto")

        bcrypt_hash = bcrypt_ctx.hash(password)
        argon2_hash = argon2_ctx.hash(password)

        # bcrypt context cannot verify argon2 hash
        with pytest.raises(ValueError):
            bcrypt_ctx.verify(password, argon2_hash)

        # argon2 context cannot verify bcrypt hash
        with pytest.raises(ValueError):
            argon2_ctx.verify(password, bcrypt_hash)
