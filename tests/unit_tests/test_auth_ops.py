from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select

from fast_domain.auth.config import AuthConfig, GoogleSignupProfile
from fast_domain.auth.models import OAuthAccount, User
from fast_domain.auth.ops import (
    KeyPairResult,
    TenantRenameCollisionError,
    TenantRenameResult,
    apply_rs256_key_files,
    build_auth_status,
    default_auth_audience,
    default_auth_issuer,
    default_auth_key_dir,
    default_auth_key_id,
    default_auth_package_name,
    default_key_paths,
    format_hook_config_call_snippet,
    format_hook_config_snippet,
    format_status_lines,
    generate_rs256_keypair,
    rename_tenant,
    resolve_or_create_token_secret,
    run_auth_doctor,
)
from fast_domain.cli.formatting import format_diagnostic_lines


def _config(**auth_overrides):
    auth = AuthConfig(enable=True)
    for key, value in auth_overrides.items():
        setattr(auth, key, value)
    return SimpleNamespace(
        auth=auth,
        exec_env="dev",
        data_path="C:/tmp/fast-domain-data",
    )


@pytest.fixture
def tenant_rename_engine():
    engine = create_engine("sqlite://")
    User.__table__.create(engine)
    OAuthAccount.__table__.create(engine)
    try:
        yield engine
    finally:
        engine.dispose()


def _insert_tenant_rename_user(connection, *, email, tenant):
    result = connection.execute(
        User.__table__.insert().values(
            email=email,
            tenant=tenant,
            hashed_password="password-hash",
            display_name="Test User",
        )
    )
    return result.inserted_primary_key[0]


def _insert_tenant_rename_oauth(connection, *, user_id, tenant, subject):
    connection.execute(
        OAuthAccount.__table__.insert().values(
            user_id=user_id,
            tenant=tenant,
            provider="google",
            subject=subject,
            email=None,
        )
    )


def test_status_does_not_include_secret_material():
    config = _config(
        algorithm="RS256",
        private_key="PRIVATE KEY BODY",
        public_key="PUBLIC KEY BODY",
        secret_key="SECRET BODY",
    )

    status = build_auth_status(config)
    lines = "\n".join(format_status_lines(status))

    assert status["has_private_key"] is True
    assert status["has_public_key"] is True
    assert status["has_secret_key"] is True
    assert status["recommended_algorithm_for_new_integrations"] == "RS256"
    assert "RS256/JWKS" in status["recommendation"]
    assert status["recommended_key_dir"] == Path("C:/tmp/fast-domain-data") / "secrets" / "auth"
    assert status["recommended_key_id"].startswith("auth-dev-rs256-")
    assert status["recommended_issuer"] == "auth-api"
    assert status["recommended_audience"] == "auth-client"
    assert "PRIVATE KEY BODY" not in lines
    assert "PUBLIC KEY BODY" not in lines
    assert "SECRET BODY" not in lines


def test_status_enumerates_google_signup_profile_mounts():
    config = _config(
        default_user_role="member",
        google_signup_profiles=[
            GoogleSignupProfile(
                path="/auth/google/id-token",
                allow_signup=False,
            ),
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=True,
                signup_role="product-user",
                allow_signup_in_production=True,
            ),
        ],
    )

    status = build_auth_status(config)

    assert status["google_signup_mounts"] == [
        {
            "path": "/auth/google/id-token",
            "tenant": "default",
            "allow_signup": False,
            "allow_signup_in_production": False,
            "effective_signup_role": "member",
        },
        {
            "path": "/product/auth/google",
            "tenant": "default",
            "allow_signup": True,
            "allow_signup_in_production": True,
            "effective_signup_role": "product-user",
        },
    ]


def test_doctor_reports_missing_rs256_keys_and_jwks():
    config = _config(
        algorithm="RS256",
        private_key=None,
        public_key=None,
        jwks_enabled=False,
        key_id=None,
    )

    diagnostics = run_auth_doctor(config)
    formatted = "\n".join(format_diagnostic_lines(diagnostics))

    assert "[fail] private_key" in formatted
    assert "[fail] public_key" in formatted
    assert "[fail] secret_key" in formatted
    assert "sign CSRF tokens" in formatted
    assert "FastAPI Users manager base class" in formatted
    assert "[fail] jwks_enabled" in formatted
    assert "[warn] key_id" in formatted
    assert "[hint] generate_rs256_keypair" in formatted


def test_doctor_checks_expected_issuer_and_audience():
    config = _config(
        access_token_issuer="mine-api",
        access_token_audience="mine-dashboard",
    )

    diagnostics = run_auth_doctor(
        config,
        expected_issuer="mine-api",
        expected_audience="mine-dashboard",
    )
    formatted = "\n".join(format_diagnostic_lines(diagnostics))

    assert "[ok] issuer" in formatted
    assert "[ok] audience" in formatted


def test_doctor_reports_expected_issuer_mismatch():
    config = _config(access_token_issuer="other-api")

    diagnostics = run_auth_doctor(config, expected_issuer="mine-api")
    formatted = "\n".join(format_diagnostic_lines(diagnostics))

    assert "[fail] issuer" in formatted
    assert "expected mine-api" in formatted


def test_doctor_reports_production_cookie_failure():
    config = _config(
        algorithm="HS256",
        secret_key="prod-secret",
        cookie_secure=False,
        allow_user_registration=False,
    )
    config.exec_env = "production"

    diagnostics = run_auth_doctor(config)
    formatted = "\n".join(format_diagnostic_lines(diagnostics))

    assert "[fail] cookie_secure" in formatted


def test_doctor_reports_google_signup_profile_role_and_production_opt_in():
    config = _config(
        algorithm="HS256",
        secret_key="prod-secret",
        google_signup_profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=True,
                allow_signup_in_production=False,
                signup_role="visitor",
            ),
        ],
    )
    config.exec_env = "production"

    diagnostics = run_auth_doctor(config)
    formatted = "\n".join(format_diagnostic_lines(diagnostics))

    assert "[warn] google_signup_mount /product/auth/google: Google account signup is enabled" in formatted
    assert "effective role visitor" in formatted
    assert "[fail] google_signup /product/auth/google" in formatted


def test_doctor_enumerates_google_signup_profiles():
    config = _config(
        google_signup_profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=True,
                signup_role="product-user",
                allow_signup_in_production=True,
            ),
        ],
    )

    diagnostics = run_auth_doctor(config)
    formatted = "\n".join(format_diagnostic_lines(diagnostics))

    assert "[warn] google_signup_mount /product/auth/google" in formatted
    assert "effective role product-user" in formatted
    assert "production opt-in is True" in formatted


def test_doctor_fails_for_dev_hs256_missing_secret_and_suggests_rs256():
    config = _config(algorithm="HS256", secret_key=None)

    diagnostics = run_auth_doctor(config)
    formatted = "\n".join(format_diagnostic_lines(diagnostics))

    assert "[warn] hs_algorithm" in formatted
    assert "RS256/JWKS is recommended" in formatted
    assert "[fail] secret_key" in formatted
    assert "project-specific secret_key in every environment" in formatted
    assert "[hint] generate_rs256_keypair" in formatted


def test_doctor_reports_configured_hs256_secret_but_still_recommends_rs256():
    config = _config(algorithm="HS256", secret_key="dev-secret")

    diagnostics = run_auth_doctor(config)
    formatted = "\n".join(format_diagnostic_lines(diagnostics))

    assert "[warn] hs_algorithm" in formatted
    assert "[ok] secret_key" in formatted
    assert "project-specific secret_key is configured" in formatted
    assert "[hint] generate_rs256_keypair" in formatted


def test_diagnostic_is_the_class_that_the_cli_package_defines():
    from fast_domain.auth import ops
    from fast_domain.auth.ops import doctor
    from fast_domain.cli import formatting

    assert ops.Diagnostic is formatting.Diagnostic
    assert doctor.Diagnostic is formatting.Diagnostic


def test_generate_rs256_keypair_writes_files_without_printing_private_material(tmp_path, capsys):
    result = generate_rs256_keypair(
        out_dir=tmp_path,
        key_id="test-key",
    )

    captured = capsys.readouterr()

    assert captured.out == ""
    assert captured.err == ""
    assert result.private_key_path == tmp_path / "test-key-private.pem"
    assert result.public_key_path == tmp_path / "test-key-public.pem"
    assert result.private_key_path.read_text(encoding="utf-8").startswith("-----BEGIN PRIVATE KEY-----")
    assert result.public_key_path.read_text(encoding="utf-8").startswith("-----BEGIN PUBLIC KEY-----")


def test_default_auth_key_id_uses_project_env_and_month():
    config = SimpleNamespace(project_name="Fast Domain!", exec_env="Dev Local")
    now = datetime(2026, 5, 6, tzinfo=timezone.utc)

    assert default_auth_key_id(config, now=now) == "fast-domain-dev-local-rs256-2026-05"


def test_default_auth_issuer_and_audience_use_project_name():
    config = SimpleNamespace(project_name="Fast Domain!")

    assert default_auth_issuer(config) == "fast-domain-api"
    assert default_auth_audience(config) == "fast-domain-client"


def test_default_auth_package_name_prefers_package_name():
    config = SimpleNamespace(project_name="Fast Domain", package_name="fast_domain")

    assert default_auth_package_name(config) == "fast_domain"


def test_format_hook_config_snippet_uses_path_references_not_key_material(tmp_path):
    result = KeyPairResult(
        private_key_path=tmp_path / "test-key-private.pem",
        public_key_path=tmp_path / "test-key-public.pem",
        key_id="test-key",
    )

    snippet = "\n".join(
        format_hook_config_snippet(
            result,
            issuer="fast-domain-api",
            audience="fast-domain-client",
        )
    )

    assert "from fast_domain.auth.ops import apply_rs256_key_files" in snippet
    assert "def apply_auth_rs256_config(config):" in snippet
    assert 'if config.package_name != "fast_domain":' not in snippet
    assert "from pathlib import Path" not in snippet
    assert 'apply_rs256_key_files(config, key_id="test-key")' in snippet
    assert 'config.auth.access_token_issuer = "fast-domain-api"' in snippet
    assert 'config.auth.access_token_audience = "fast-domain-client"' in snippet
    assert "-private.pem" not in snippet
    assert "-public.pem" not in snippet
    assert "Path(config.data_path)" not in snippet
    assert "config.auth.private_key" not in snippet
    assert "config.auth.public_key" not in snippet
    assert "BEGIN PRIVATE KEY" not in snippet


def test_format_hook_config_call_snippet_calls_helper():
    snippet = "\n".join(format_hook_config_call_snippet(package_name="fast_domain"))

    assert "def hook_config(config):" in snippet
    assert 'if config.package_name == "fast_domain":' in snippet
    assert "    ..." in snippet
    assert "        apply_auth_rs256_config(config)" in snippet
    assert "return config" in snippet


def test_generate_rs256_keypair_refuses_overwrite_without_force(tmp_path):
    generate_rs256_keypair(out_dir=tmp_path, key_id="test-key")

    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        generate_rs256_keypair(out_dir=tmp_path, key_id="test-key")


def test_generate_rs256_keypair_allows_force(tmp_path):
    first = generate_rs256_keypair(out_dir=tmp_path, key_id="test-key")
    first_private = first.private_key_path.read_text(encoding="utf-8")

    second = generate_rs256_keypair(out_dir=tmp_path, key_id="test-key", force=True)
    second_private = second.private_key_path.read_text(encoding="utf-8")

    assert first.private_key_path == second.private_key_path
    assert first_private != second_private


@pytest.mark.skipif(os.name == "nt", reason="POSIX file mode is not meaningful on Windows")
def test_generate_rs256_keypair_creates_private_key_with_mode_0600(tmp_path):
    import stat

    result = generate_rs256_keypair(out_dir=tmp_path, key_id="test-key")

    mode = stat.S_IMODE(result.private_key_path.stat().st_mode)
    assert mode == stat.S_IRUSR | stat.S_IWUSR


@pytest.mark.skipif(os.name == "nt", reason="POSIX file mode is not meaningful on Windows")
def test_generate_rs256_keypair_creates_key_dir_with_mode_0700(tmp_path):
    import stat

    out_dir = tmp_path / "secrets" / "auth"
    generate_rs256_keypair(out_dir=out_dir, key_id="test-key")

    mode = stat.S_IMODE(out_dir.stat().st_mode)
    assert mode == stat.S_IRWXU


@pytest.mark.skipif(os.name == "nt", reason="POSIX file mode is not meaningful on Windows")
def test_generate_rs256_keypair_force_fixes_a_loosely_permissioned_private_key(tmp_path):
    import stat

    first = generate_rs256_keypair(out_dir=tmp_path, key_id="test-key")
    first.private_key_path.chmod(0o644)

    generate_rs256_keypair(out_dir=tmp_path, key_id="test-key", force=True)

    mode = stat.S_IMODE(first.private_key_path.stat().st_mode)
    assert mode == stat.S_IRUSR | stat.S_IWUSR


@pytest.mark.skipif(os.name == "nt", reason="POSIX file mode is not meaningful on Windows")
def test_generate_rs256_keypair_force_fixes_a_loosely_permissioned_public_key(tmp_path):
    import stat

    first = generate_rs256_keypair(out_dir=tmp_path, key_id="test-key")
    first.public_key_path.chmod(0o666)

    generate_rs256_keypair(out_dir=tmp_path, key_id="test-key", force=True)

    mode = stat.S_IMODE(first.public_key_path.stat().st_mode)
    assert mode == stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH


def test_default_auth_key_dir_uses_data_path():
    config = SimpleNamespace(data_path="C:/tmp/data")

    assert default_auth_key_dir(config) == Path("C:/tmp/data") / "secrets" / "auth"


def test_default_key_paths_matches_default_auth_key_dir():
    private_key_path, public_key_path = default_key_paths("C:/tmp/data", "test-key")

    key_dir = default_auth_key_dir(SimpleNamespace(data_path="C:/tmp/data"))
    assert private_key_path == key_dir / "test-key-private.pem"
    assert public_key_path == key_dir / "test-key-public.pem"


def test_format_hook_config_snippet_with_custom_key_dir_passes_key_dir_arg(tmp_path):
    result = KeyPairResult(
        private_key_path=tmp_path / "test-key-private.pem",
        public_key_path=tmp_path / "test-key-public.pem",
        key_id="test-key",
    )

    snippet = "\n".join(
        format_hook_config_snippet(
            result,
            issuer="fast-domain-api",
            audience="fast-domain-client",
            use_default_key_dir=False,
        )
    )

    assert f'key_dir="{tmp_path.as_posix()}"' in snippet
    assert "-private.pem" not in snippet
    assert "-public.pem" not in snippet


def test_apply_rs256_key_files_sets_config_fields_and_returns_true(tmp_path):
    generate_rs256_keypair(out_dir=tmp_path, key_id="test-key")
    config = _config(algorithm="HS256", private_key=None, public_key=None, key_id=None)

    found = apply_rs256_key_files(config, key_id="test-key", key_dir=tmp_path)

    assert found is True
    assert config.auth.algorithm == "RS256"
    assert config.auth.key_id == "test-key"
    assert config.auth.private_key.startswith("-----BEGIN PRIVATE KEY-----")
    assert config.auth.public_key.startswith("-----BEGIN PUBLIC KEY-----")


def test_apply_rs256_key_files_is_noop_when_keys_are_missing(tmp_path):
    config = _config(algorithm="HS256", private_key=None, public_key=None, key_id=None)

    found = apply_rs256_key_files(config, key_id="missing-key", key_dir=tmp_path)

    assert found is False
    assert config.auth.algorithm == "HS256"
    assert config.auth.private_key is None
    assert config.auth.public_key is None
    assert config.auth.key_id is None


def test_apply_rs256_key_files_defaults_key_id_and_key_dir(tmp_path):
    config = SimpleNamespace(
        auth=AuthConfig(enable=True),
        project_name="Fast Domain!",
        exec_env="dev",
        data_path=str(tmp_path),
    )
    now = datetime(2026, 5, 6, tzinfo=timezone.utc)
    resolved_key_id = default_auth_key_id(config, now=now)
    generate_rs256_keypair(out_dir=default_auth_key_dir(config), key_id=resolved_key_id)

    found = apply_rs256_key_files(config, key_id=resolved_key_id)

    assert found is True
    assert config.auth.key_id == resolved_key_id


def test_resolve_or_create_token_secret_prefers_env_var(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_TOKEN_SECRET", "from-env")

    secret = resolve_or_create_token_secret(tmp_path, env_var="TEST_TOKEN_SECRET")

    assert secret == "from-env"
    assert not (tmp_path / "secrets" / "auth" / "token-secret.key").exists()


def test_resolve_or_create_token_secret_read_only_prefers_env_var(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_TOKEN_SECRET", "from-env")

    secret = resolve_or_create_token_secret(
        tmp_path,
        env_var="TEST_TOKEN_SECRET",
        create=False,
    )

    assert secret == "from-env"
    assert not (tmp_path / "secrets").exists()


def test_resolve_or_create_token_secret_creates_and_persists_file(tmp_path):
    first = resolve_or_create_token_secret(tmp_path)
    second = resolve_or_create_token_secret(tmp_path)

    secret_path = tmp_path / "secrets" / "auth" / "token-secret.key"
    assert first == second
    assert secret_path.read_text(encoding="utf-8").strip() == first


def test_resolve_or_create_token_secret_does_not_overwrite_existing_file(tmp_path):
    secret_dir = tmp_path / "secrets" / "auth"
    secret_dir.mkdir(parents=True)
    secret_path = secret_dir / "token-secret.key"
    secret_path.write_text("existing-secret", encoding="utf-8")

    secret = resolve_or_create_token_secret(tmp_path)

    assert secret == "existing-secret"
    assert secret_path.read_text(encoding="utf-8") == "existing-secret"


def test_resolve_or_create_token_secret_read_only_reads_file_without_changing_directory(
    tmp_path, monkeypatch
):
    secret_dir = tmp_path / "secrets" / "auth"
    secret_dir.mkdir(parents=True)
    secret_path = secret_dir / "token-secret.key"
    secret_path.write_text("existing-secret", encoding="utf-8")

    def fail_if_directory_is_changed(_path):
        raise AssertionError("read-only lookup must not create or chmod directories")

    monkeypatch.setattr(
        "fast_domain.auth.ops.keys._ensure_restricted_key_dir",
        fail_if_directory_is_changed,
    )

    secret = resolve_or_create_token_secret(tmp_path, create=False)

    assert secret == "existing-secret"


def test_resolve_or_create_token_secret_read_only_returns_none_without_file(tmp_path):
    secret = resolve_or_create_token_secret(tmp_path, create=False)

    assert secret is None
    assert not (tmp_path / "secrets").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX file mode is not meaningful on Windows")
def test_resolve_or_create_token_secret_creates_file_with_mode_0600(tmp_path):
    import stat

    resolve_or_create_token_secret(tmp_path)

    secret_path = tmp_path / "secrets" / "auth" / "token-secret.key"
    mode = stat.S_IMODE(secret_path.stat().st_mode)
    assert mode == stat.S_IRUSR | stat.S_IWUSR


@pytest.mark.skipif(os.name == "nt", reason="POSIX file mode is not meaningful on Windows")
def test_resolve_or_create_token_secret_creates_key_dir_with_mode_0700(tmp_path):
    import stat

    resolve_or_create_token_secret(tmp_path)

    key_dir = tmp_path / "secrets" / "auth"
    mode = stat.S_IMODE(key_dir.stat().st_mode)
    assert mode == stat.S_IRWXU


@pytest.mark.skipif(os.name == "nt", reason="POSIX file mode is not meaningful on Windows")
def test_resolve_or_create_token_secret_restricts_a_preexisting_loose_key_dir(tmp_path):
    import stat

    key_dir = tmp_path / "secrets" / "auth"
    key_dir.mkdir(parents=True)
    key_dir.chmod(0o755)

    resolve_or_create_token_secret(tmp_path)

    mode = stat.S_IMODE(key_dir.stat().st_mode)
    assert mode == stat.S_IRWXU


def test_rename_tenant_dry_run_counts_rows_without_changing_them(tenant_rename_engine):
    with tenant_rename_engine.begin() as connection:
        user_id = _insert_tenant_rename_user(
            connection,
            email="tenant-user@example.com",
            tenant="old-tenant",
        )
        _insert_tenant_rename_oauth(
            connection,
            user_id=user_id,
            tenant="old-tenant",
            subject="tenant-user",
        )

        result = rename_tenant(connection, "old-tenant", "new-tenant")

        assert isinstance(result, TenantRenameResult)
        assert result.from_tenant == "old-tenant"
        assert result.to_tenant == "new-tenant"
        assert result.executed is False
        assert result.row_counts == {"auth_users": 1, "auth_oauth_accounts": 1}
        assert result.collisions == {}
        assert connection.scalar(select(User.tenant)) == "old-tenant"
        assert connection.scalar(select(OAuthAccount.tenant)) == "old-tenant"


def test_rename_tenant_execute_returns_update_rowcounts(tenant_rename_engine):
    with tenant_rename_engine.begin() as connection:
        user_id = _insert_tenant_rename_user(
            connection,
            email="tenant-user@example.com",
            tenant="old-tenant",
        )
        _insert_tenant_rename_oauth(
            connection,
            user_id=user_id,
            tenant="old-tenant",
            subject="tenant-user",
        )

        result = rename_tenant(connection, "old-tenant", "new-tenant", execute=True)

        assert result.executed is True
        assert result.row_counts == {"auth_users": 1, "auth_oauth_accounts": 1}
        assert result.collisions == {}
        assert connection.scalar(select(User.tenant)) == "new-tenant"
        assert connection.scalar(select(OAuthAccount.tenant)) == "new-tenant"


@pytest.mark.parametrize(
    ("collision_table", "expected_constraint"),
    [
        ("auth_users", "uq_auth_users_tenant_email"),
        (
            "auth_oauth_accounts",
            "uq_auth_oauth_accounts_tenant_provider_subject",
        ),
    ],
)
def test_rename_tenant_collision_dry_run_and_execute_leave_both_tables_unchanged(
    tenant_rename_engine,
    collision_table,
    expected_constraint,
):
    with tenant_rename_engine.begin() as connection:
        source_email = (
            "shared@example.com"
            if collision_table == "auth_users"
            else "source@example.com"
        )
        target_email = (
            "shared@example.com"
            if collision_table == "auth_users"
            else "target@example.com"
        )
        source_subject = (
            "shared-subject"
            if collision_table == "auth_oauth_accounts"
            else "source-subject"
        )
        target_subject = (
            "shared-subject"
            if collision_table == "auth_oauth_accounts"
            else "target-subject"
        )
        source_user = _insert_tenant_rename_user(
            connection,
            email=source_email,
            tenant="old-tenant",
        )
        target_user = _insert_tenant_rename_user(
            connection,
            email=target_email,
            tenant="new-tenant",
        )
        _insert_tenant_rename_oauth(
            connection,
            user_id=source_user,
            tenant="old-tenant",
            subject=source_subject,
        )
        _insert_tenant_rename_oauth(
            connection,
            user_id=target_user,
            tenant="new-tenant",
            subject=target_subject,
        )

        dry_run = rename_tenant(connection, "old-tenant", "new-tenant")

        assert dry_run.executed is False
        assert dry_run.collisions == {expected_constraint: 1}
        with pytest.raises(TenantRenameCollisionError) as exc_info:
            rename_tenant(connection, "old-tenant", "new-tenant", execute=True)

        assert exc_info.value.collisions == {expected_constraint: 1}
        assert str(exc_info.value) == (
            f"Tenant rename aborted due to collision on {expected_constraint}; "
            "no rows were changed."
        )
        assert connection.scalars(
            select(User.tenant)
            .where(User.id.in_((source_user, target_user)))
            .order_by(User.id)
        ).all() == ["old-tenant", "new-tenant"]
        assert connection.scalars(
            select(OAuthAccount.tenant)
            .where(OAuthAccount.user_id.in_((source_user, target_user)))
            .order_by(OAuthAccount.user_id)
        ).all() == ["old-tenant", "new-tenant"]


def test_rename_tenant_execute_is_idempotent(tenant_rename_engine):
    with tenant_rename_engine.begin() as connection:
        user_id = _insert_tenant_rename_user(
            connection,
            email="tenant-user@example.com",
            tenant="old-tenant",
        )
        _insert_tenant_rename_oauth(
            connection,
            user_id=user_id,
            tenant="old-tenant",
            subject="tenant-user",
        )

        rename_tenant(connection, "old-tenant", "new-tenant", execute=True)
        result = rename_tenant(connection, "old-tenant", "new-tenant", execute=True)

        assert result.executed is True
        assert result.row_counts == {"auth_users": 0, "auth_oauth_accounts": 0}
        assert result.collisions == {}


def test_rename_tenant_does_not_commit_the_callers_transaction(tenant_rename_engine):
    with tenant_rename_engine.begin() as connection:
        user_id = _insert_tenant_rename_user(
            connection,
            email="tenant-user@example.com",
            tenant="old-tenant",
        )
        _insert_tenant_rename_oauth(
            connection,
            user_id=user_id,
            tenant="old-tenant",
            subject="tenant-user",
        )

    with pytest.raises(RuntimeError, match="rollback caller transaction"):
        with tenant_rename_engine.begin() as connection:
            rename_tenant(connection, "old-tenant", "new-tenant", execute=True)
            raise RuntimeError("rollback caller transaction")

    with tenant_rename_engine.connect() as connection:
        assert connection.scalar(select(User.tenant)) == "old-tenant"
        assert connection.scalar(select(OAuthAccount.tenant)) == "old-tenant"


@pytest.mark.parametrize(
    ("from_tenant", "to_tenant", "message"),
    [
        ("Old Tenant", "new-tenant", "lowercase tenant slug"),
        ("old-tenant", "New Tenant", "lowercase tenant slug"),
        ("same", "same", "must be different"),
    ],
)
def test_rename_tenant_validates_before_executing_sql(from_tenant, to_tenant, message):
    class FailingConnection:
        def execute(self, *_args, **_kwargs):
            raise AssertionError("validation must happen before SQL execution")

    with pytest.raises(ValueError, match=message):
        rename_tenant(FailingConnection(), from_tenant, to_tenant)
