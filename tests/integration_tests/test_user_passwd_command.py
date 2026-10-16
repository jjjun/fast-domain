"""Integration tests for auth operator password CLIs."""

from __future__ import annotations

import pytest

from fast_domain.auth.manager import get_password_helper
from fast_domain.auth.models import User

pytestmark = pytest.mark.usefixtures("clear_users")


def _create_user(
    db_test, *, email: str, password: str, role: str = "user", tenant: str = "default"
) -> User:
    user = User(
        email=email,
        hashed_password=get_password_helper().hash(password),
        role=role,
        tenant=tenant,
        display_name=email.split("@")[0],
        is_active=True,
        is_verified=True,
        is_superuser=False,
    )
    db_test.add(user)
    db_test.flush()
    return user


@pytest.fixture
def auth_enabled(test_config):
    test_config.auth.enable = True
    test_config.auth.secret_key = "test-secret-key-with-at-least-32-bytes"
    return test_config


@pytest.fixture
def cli_preflight_ok(monkeypatch):
    from fast_domain.auth.scripts import _cli

    monkeypatch.setattr(_cli, "load_models_quietly", lambda context: None)
    monkeypatch.setattr(_cli, "ensure_auth_users_table", lambda: None)


def test_reset_user_password_updates_existing_user_hash(db_test, auth_enabled):
    from fast_domain.auth.scripts.user_passwd import reset_user_password

    user = _create_user(db_test, email="user@example.com", password="old-password")
    old_hash = user.hashed_password
    old_token_version = user.token_version

    reset_user_password(
        email="user@example.com",
        password="new-password",
        session=db_test,
    )

    db_test.refresh(user)
    assert user.hashed_password != "new-password"
    assert user.hashed_password != old_hash
    assert user.hashed_password.startswith("$argon2")
    assert user.token_version != old_token_version

    helper = get_password_helper()
    old_valid, _ = helper.verify_and_update("old-password", user.hashed_password)
    new_valid, updated_hash = helper.verify_and_update("new-password", user.hashed_password)
    assert old_valid is False
    assert new_valid is True
    assert updated_hash is None


def test_reset_user_password_unknown_email_raises(db_test, auth_enabled):
    from fast_domain.auth.scripts.user_passwd import reset_user_password

    with pytest.raises(ValueError) as exc_info:
        reset_user_password(
            email="missing@example.com",
            password="new-password",
            session=db_test,
        )

    assert "does not exist" in str(exc_info.value)


def test_reset_user_password_rejects_default_password_for_admin(db_test, auth_enabled):
    from fast_domain.auth.config import AuthProductionConfigError
    from fast_domain.auth.scripts.user_passwd import reset_user_password

    _create_user(
        db_test,
        email="admin@example.com",
        password="old-password",
        role="admin",
    )

    with pytest.raises(AuthProductionConfigError, match="default admin password"):
        reset_user_password(
            email="admin@example.com",
            password="admin123",
            session=db_test,
        )


@pytest.mark.parametrize("password", ["", "short"])
def test_reset_user_password_rejects_short_passwords(db_test, auth_enabled, password):
    from fast_domain.auth.scripts.user_passwd import reset_user_password

    user = _create_user(
        db_test,
        email="weak-password@example.com",
        password="old-password",
    )
    old_hash = user.hashed_password

    with pytest.raises(ValueError, match="at least 8 characters"):
        reset_user_password(
            email="weak-password@example.com",
            password=password,
            session=db_test,
        )

    db_test.refresh(user)
    assert user.hashed_password == old_hash


def test_reset_user_password_allows_non_admin_user(db_test, auth_enabled):
    from fast_domain.auth.scripts.user_passwd import reset_user_password

    user = _create_user(
        db_test,
        email="member@example.com",
        password="old-password",
        role="user",
    )

    reset_user_password(
        email="member@example.com",
        password="new-password",
        session=db_test,
    )

    db_test.refresh(user)
    valid, _ = get_password_helper().verify_and_update(
        "new-password",
        user.hashed_password,
    )
    assert user.role == "user"
    assert valid is True


def test_reset_user_password_uses_config_tenant_by_default(db_test, auth_enabled):
    from fast_domain.auth.scripts.user_passwd import reset_user_password

    user = _create_user(
        db_test,
        email="default-tenant@example.com",
        password="old-password",
        tenant="default",
    )

    reset_user_password(
        email="default-tenant@example.com",
        password="new-password",
        session=db_test,
    )

    db_test.refresh(user)
    assert user.tenant == "default"
    valid, _ = get_password_helper().verify_and_update(
        "new-password",
        user.hashed_password,
    )
    assert valid is True


def test_reset_user_password_accepts_explicit_tenant(db_test, auth_enabled):
    from fast_domain.auth.scripts.user_passwd import reset_user_password

    user = _create_user(
        db_test,
        email="acme-user@example.com",
        password="old-password",
        tenant="acme",
    )

    reset_user_password(
        email="acme-user@example.com",
        password="new-password",
        tenant="acme",
        session=db_test,
    )

    db_test.refresh(user)
    assert user.tenant == "acme"
    valid, _ = get_password_helper().verify_and_update(
        "new-password",
        user.hashed_password,
    )
    assert valid is True


def test_reset_user_password_same_email_in_two_tenants_resets_only_targeted_account(
    db_test, auth_enabled
):
    from fast_domain.auth.scripts.user_passwd import reset_user_password

    default_user = _create_user(
        db_test,
        email="shared@example.com",
        password="old-password",
        tenant="default",
    )
    acme_user = _create_user(
        db_test,
        email="shared@example.com",
        password="old-password",
        tenant="acme",
    )

    reset_user_password(
        email="shared@example.com",
        password="new-password",
        tenant="acme",
        session=db_test,
    )

    db_test.refresh(default_user)
    db_test.refresh(acme_user)

    default_valid, _ = get_password_helper().verify_and_update(
        "new-password",
        default_user.hashed_password,
    )
    acme_valid, _ = get_password_helper().verify_and_update(
        "new-password",
        acme_user.hashed_password,
    )
    assert default_valid is False
    assert acme_valid is True


def test_create_admin_cli_happy_path(
    db_test,
    auth_enabled,
    cli_preflight_ok,
    monkeypatch,
    capsys,
):
    from fast_domain.auth.scripts import create_admin

    original_create_admin_user = create_admin.create_admin_user

    def create_admin_user_with_test_session(**kwargs):
        original_create_admin_user(**kwargs, session=db_test)

    monkeypatch.setattr(
        create_admin,
        "create_admin_user",
        create_admin_user_with_test_session,
    )

    code = create_admin.main(
        [
            "--email",
            "admin@example.com",
            "--password",
            "cli-secret",
            "--display-name",
            "CLI Admin",
        ]
    )

    output = capsys.readouterr().out
    user = db_test.query(User).filter(User.email == "admin@example.com").one()
    assert code == 0
    assert user.display_name == "CLI Admin"
    assert "cli-secret" not in output
    assert user.hashed_password not in output


def test_user_passwd_cli_happy_path(
    db_test,
    auth_enabled,
    cli_preflight_ok,
    monkeypatch,
    capsys,
):
    from fast_domain.auth.scripts import _cli, user_passwd

    user = _create_user(db_test, email="user@example.com", password="old-password")
    original_reset_user_password = user_passwd.reset_user_password

    def reset_user_password_with_test_session(**kwargs):
        original_reset_user_password(**kwargs, session=db_test)

    monkeypatch.setattr(
        user_passwd,
        "reset_user_password",
        reset_user_password_with_test_session,
    )
    monkeypatch.setattr(_cli, "prompt_password", lambda *args, **kwargs: "new-password")

    code = user_passwd.main(["--email", "user@example.com"])

    output = capsys.readouterr().out
    db_test.refresh(user)
    valid, _ = get_password_helper().verify_and_update(
        "new-password",
        user.hashed_password,
    )
    assert code == 0
    assert valid is True
    assert "new-password" not in output
    assert user.hashed_password not in output


def test_user_passwd_cli_confirmation_mismatch_returns_1(
    cli_preflight_ok,
    monkeypatch,
    capsys,
):
    from fast_domain.auth.scripts import _cli, user_passwd

    def raise_mismatch(*args, **kwargs):
        raise ValueError("password confirmation does not match")

    monkeypatch.setattr(_cli, "prompt_password", raise_mismatch)

    code = user_passwd.main(["--email", "user@example.com"])

    output = capsys.readouterr().out
    assert code == 1
    assert "password confirmation does not match" in output


def test_create_admin_cli_empty_email_returns_1(
    cli_preflight_ok,
    monkeypatch,
    capsys,
):
    from fast_domain.auth.scripts import create_admin

    monkeypatch.setattr("builtins.input", lambda prompt: "")

    code = create_admin.main(["--email", "", "--password", "cli-secret"])

    output = capsys.readouterr().out
    assert code == 1
    assert "email must not be empty" in output
    assert "cli-secret" not in output


def test_user_passwd_cli_missing_auth_users_table_returns_1(monkeypatch, capsys):
    from fast_domain.auth.scripts import _cli, user_passwd

    monkeypatch.setattr(_cli, "load_models_quietly", lambda context: None)

    def raise_missing_table():
        raise RuntimeError("auth_users table does not exist. Run migrations.")

    monkeypatch.setattr(_cli, "ensure_auth_users_table", raise_missing_table)

    code = user_passwd.main(["--email", "user@example.com"])

    output = capsys.readouterr().out
    assert code == 1
    assert "auth_users table does not exist" in output
