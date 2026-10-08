from contextlib import contextmanager
from types import SimpleNamespace

from fast_domain.auth.models import OAuthAccount, User
from fast_domain.auth.ops import Diagnostic, KeyPairResult
from fast_domain.auth.tasks.auth import (
    create_admin,
    doctor,
    generate_rs256_keypair,
    reclaim_linked_unverified,
    status,
)


def test_create_admin_task_delegates_to_script(monkeypatch):
    called = {}

    def fake_create_admin_user_sync(tenant=None):
        called["ok"] = True
        called["tenant"] = tenant

    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.create_admin_user_sync",
        fake_create_admin_user_sync,
    )

    create_admin.body(object())

    assert called == {"ok": True, "tenant": None}


def test_create_admin_task_forwards_explicit_tenant(monkeypatch):
    called = {}

    def fake_create_admin_user_sync(tenant=None):
        called["tenant"] = tenant

    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.create_admin_user_sync",
        fake_create_admin_user_sync,
    )

    create_admin.body(object(), tenant="acme")

    assert called == {"tenant": "acme"}


def test_status_task_prints_safe_status(monkeypatch, capsys):
    config = SimpleNamespace()

    monkeypatch.setattr("fast_domain.config.config", config)
    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.build_auth_status",
        lambda _config: {"algorithm": "RS256", "has_private_key": True},
    )

    status.body(object())

    output = capsys.readouterr().out
    assert "algorithm = RS256" in output
    assert "has_private_key = true" in output


def test_doctor_task_prints_diagnostics(monkeypatch, capsys):
    config = SimpleNamespace()

    monkeypatch.setattr("fast_domain.config.config", config)
    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.run_auth_doctor",
        lambda _config, **_kwargs: [Diagnostic("ok", "algorithm", "algorithm is RS256")],
    )

    doctor.body(object(), expected_issuer="mine-api", expected_audience="mine-dashboard")

    output = capsys.readouterr().out
    assert "[ok] algorithm: algorithm is RS256" in output


def test_doctor_task_prints_colored_diagnostics_when_stdout_is_tty(monkeypatch, capsys):
    config = SimpleNamespace()

    monkeypatch.setattr("fast_domain.config.config", config)
    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.run_auth_doctor",
        lambda _config, **_kwargs: [Diagnostic("warn", "secret_key", "not configured")],
    )
    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.should_use_color",
        lambda **_kwargs: True,
    )

    doctor.body(object())

    output = capsys.readouterr().out
    assert "\033[33m[warn]\033[0m secret_key: not configured" in output


def test_doctor_task_no_color_forces_plain_output(monkeypatch, capsys):
    config = SimpleNamespace()
    captured = {}

    monkeypatch.setattr("fast_domain.config.config", config)
    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.run_auth_doctor",
        lambda _config, **_kwargs: [Diagnostic("warn", "secret_key", "not configured")],
    )

    def fake_should_use_color(**kwargs):
        captured.update(kwargs)
        return kwargs["color"] is not False

    monkeypatch.setattr("fast_domain.auth.tasks.auth.should_use_color", fake_should_use_color)

    doctor.body(object(), no_color=True)

    output = capsys.readouterr().out
    assert captured == {"color": False}
    assert "[warn] secret_key: not configured" in output
    assert "\033[" not in output


def test_doctor_task_strict_exits_on_failure(monkeypatch):
    config = SimpleNamespace()

    monkeypatch.setattr("fast_domain.config.config", config)
    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.run_auth_doctor",
        lambda _config, **_kwargs: [Diagnostic("fail", "jwks", "not reachable")],
    )

    try:
        doctor.body(object(), strict=True)
    except SystemExit as exc:
        assert exc.code == 1
    else:
        raise AssertionError("doctor strict mode should exit on fail diagnostics")


def test_generate_rs256_keypair_task_prints_paths_not_key_material(monkeypatch, tmp_path, capsys):
    config = SimpleNamespace(data_path=str(tmp_path / "data"))
    result = KeyPairResult(
        private_key_path=tmp_path / "private.pem",
        public_key_path=tmp_path / "public.pem",
        key_id="test-key",
    )

    monkeypatch.setattr("fast_domain.config.config", config)
    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.generate_rs256_keypair_files",
        lambda **_kwargs: result,
    )

    generate_rs256_keypair.body(object(), key_id="test-key")

    output = capsys.readouterr().out
    assert "private_key:" in output
    assert "public_key :" in output
    assert "test-key" in output
    assert "Add this to config_hook.py:" in output
    assert "```:config_hook.py" in output
    assert output.rstrip().endswith("```")
    assert "from pathlib import Path" not in output
    assert "from fast_domain.auth.ops import apply_rs256_key_files" in output
    assert "def apply_auth_rs256_config(config):" in output
    assert 'apply_rs256_key_files(config, key_id="test-key")' in output
    assert 'if config.package_name == "auth":' in output
    assert "apply_auth_rs256_config(config)" in output
    assert 'config.auth.access_token_issuer = "auth-api"' in output
    assert 'config.auth.access_token_audience = "auth-client"' in output
    assert "-private.pem" not in output
    assert "-public.pem" not in output
    assert "BEGIN PRIVATE KEY" not in output


def test_generate_rs256_keypair_task_uses_recommended_key_id(monkeypatch, tmp_path):
    config = SimpleNamespace(data_path=str(tmp_path / "data"))
    captured = {}

    def fake_generate_rs256_keypair(**kwargs):
        captured.update(kwargs)
        return KeyPairResult(
            private_key_path=tmp_path / "auth-dev-rs256-2026-05-private.pem",
            public_key_path=tmp_path / "auth-dev-rs256-2026-05-public.pem",
            key_id=kwargs["key_id"],
        )

    monkeypatch.setattr("fast_domain.config.config", config)
    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.default_auth_key_id",
        lambda _config: "auth-dev-rs256-2026-05",
    )
    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.generate_rs256_keypair_files",
        fake_generate_rs256_keypair,
    )

    generate_rs256_keypair.body(object())

    assert captured["key_id"] == "auth-dev-rs256-2026-05"
    assert captured["out_dir"] == tmp_path / "data" / "secrets" / "auth"


def test_generate_rs256_keypair_task_accepts_issuer_and_audience(monkeypatch, tmp_path, capsys):
    config = SimpleNamespace(data_path=str(tmp_path / "data"))

    monkeypatch.setattr("fast_domain.config.config", config)
    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.generate_rs256_keypair_files",
        lambda **kwargs: KeyPairResult(
            private_key_path=tmp_path / f"{kwargs['key_id']}-private.pem",
            public_key_path=tmp_path / f"{kwargs['key_id']}-public.pem",
            key_id=kwargs["key_id"],
        ),
    )

    generate_rs256_keypair.body(
        object(),
        key_id="test-key",
        issuer="mine-api",
        audience="mine-dashboard",
    )

    output = capsys.readouterr().out
    assert 'config.auth.access_token_issuer = "mine-api"' in output
    assert 'config.auth.access_token_audience = "mine-dashboard"' in output


def test_generate_rs256_keypair_task_reprints_template_for_existing_key_pair(
    monkeypatch,
    tmp_path,
    capsys,
):
    config = SimpleNamespace(data_path=str(tmp_path / "data"), package_name="fast_domain")
    key_dir = tmp_path / "data" / "secrets" / "auth"
    key_dir.mkdir(parents=True)
    (key_dir / "test-key-private.pem").write_text("private", encoding="utf-8")
    (key_dir / "test-key-public.pem").write_text("public", encoding="utf-8")

    def fail_generate(**_kwargs):
        raise AssertionError("existing complete key pair should not be regenerated")

    monkeypatch.setattr("fast_domain.config.config", config)
    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.generate_rs256_keypair_files",
        fail_generate,
    )

    generate_rs256_keypair.body(object(), key_id="test-key")

    output = capsys.readouterr().out
    assert "existing key pair found; no files were overwritten." in output
    assert "Use --force to overwrite these files" in output
    assert "Add this to config_hook.py:" in output
    assert "```:config_hook.py" in output
    assert 'if config.package_name == "fast_domain":' in output
    assert 'apply_rs256_key_files(config, key_id="test-key")' in output


def test_generate_rs256_keypair_task_exits_for_partial_existing_key_pair(
    monkeypatch,
    tmp_path,
    capsys,
):
    config = SimpleNamespace(data_path=str(tmp_path / "data"))
    key_dir = tmp_path / "data" / "secrets" / "auth"
    key_dir.mkdir(parents=True)
    (key_dir / "test-key-private.pem").write_text("private", encoding="utf-8")

    monkeypatch.setattr("fast_domain.config.config", config)

    try:
        generate_rs256_keypair.body(object(), key_id="test-key")
    except SystemExit as exc:
        assert exc.code == 1
    else:
        raise AssertionError("partial existing key pair should exit")

    output = capsys.readouterr().out
    assert "error: found a partial existing key pair" in output
    assert "No files were overwritten." in output


@contextmanager
def _test_auth_transaction(session):
    try:
        yield session
        session.flush()
    except BaseException:
        session.rollback()
        raise


def _add_google_reclaim_user(
    session,
    *,
    email,
    tenant="default",
    verified=False,
    provider="google",
    linked=True,
):
    user = User(
        email=email,
        hashed_password="old-password-hash",
        display_name="Reclaim Test User",
        role="user",
        tenant=tenant,
        is_verified=verified,
        token_version=f"old-token-{tenant}-{email.split('@')[0]}",
    )
    session.add(user)
    session.flush()
    if linked:
        session.add(
            OAuthAccount(
                user_id=user.id,
                tenant=tenant,
                provider=provider,
                subject=f"{provider}-{tenant}-{email}",
                email=email,
            )
        )
        session.flush()
    return user


def _use_auth_test_session(monkeypatch, session):
    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.get_reusable_sync_transaction",
        lambda: _test_auth_transaction(session),
    )


def test_reclaim_linked_unverified_task_is_cli_only():
    assert reclaim_linked_unverified.api_enabled is False


def test_reclaim_linked_unverified_dry_run_reports_ids_without_changes(
    monkeypatch,
    capsys,
    db_test,
):
    linked_default = _add_google_reclaim_user(
        db_test,
        email="dry-default@example.com",
    )
    linked_acme = _add_google_reclaim_user(
        db_test,
        email="dry-acme@example.com",
        tenant="acme",
    )
    verified_linked = _add_google_reclaim_user(
        db_test,
        email="dry-verified@example.com",
        verified=True,
    )
    unlinked = _add_google_reclaim_user(
        db_test,
        email="dry-unlinked@example.com",
        linked=False,
    )
    other_provider = _add_google_reclaim_user(
        db_test,
        email="dry-other-provider@example.com",
        provider="github",
    )
    _use_auth_test_session(monkeypatch, db_test)
    before = {
        user.id: (user.is_verified, user.hashed_password, user.token_version)
        for user in (linked_default, linked_acme, verified_linked, unlinked, other_provider)
    }

    reclaim_linked_unverified.body(object())

    output = capsys.readouterr().out
    assert f"tenant=default count=1 user_ids=[{linked_default.id}]" in output
    assert f"tenant=acme count=1 user_ids=[{linked_acme.id}]" in output
    assert "Dry run: no accounts were changed." in output
    assert all(user.email not in output for user in (
        linked_default,
        linked_acme,
        verified_linked,
        unlinked,
        other_provider,
    ))
    assert {
        user.id: (user.is_verified, user.hashed_password, user.token_version)
        for user in (linked_default, linked_acme, verified_linked, unlinked, other_provider)
    } == before


def test_reclaim_linked_unverified_apply_is_scoped_and_idempotent(
    monkeypatch,
    capsys,
    db_test,
):
    linked_default = _add_google_reclaim_user(
        db_test,
        email="apply-default@example.com",
    )
    linked_acme = _add_google_reclaim_user(
        db_test,
        email="apply-acme@example.com",
        tenant="acme",
    )
    verified_linked = _add_google_reclaim_user(
        db_test,
        email="apply-verified@example.com",
        verified=True,
    )
    unlinked = _add_google_reclaim_user(
        db_test,
        email="apply-unlinked@example.com",
        linked=False,
    )
    other_provider = _add_google_reclaim_user(
        db_test,
        email="apply-other-provider@example.com",
        provider="github",
    )
    _use_auth_test_session(monkeypatch, db_test)
    untouched = {
        user.id: (user.is_verified, user.hashed_password, user.token_version)
        for user in (verified_linked, unlinked, other_provider)
    }
    eligible_before = {
        user.id: (user.hashed_password, user.token_version)
        for user in (linked_default, linked_acme)
    }

    reclaim_linked_unverified.body(object(), apply=True)

    output = capsys.readouterr().out
    assert "tenant=default reclaimed=1" in output
    assert "tenant=acme reclaimed=1" in output
    for user in (linked_default, linked_acme):
        assert user.is_verified is True
        assert user.hashed_password != eligible_before[user.id][0]
        assert user.token_version != eligible_before[user.id][1]
    assert {
        user.id: (user.is_verified, user.hashed_password, user.token_version)
        for user in (verified_linked, unlinked, other_provider)
    } == untouched
    assert all(
        user.email not in output
        for user in (linked_default, linked_acme, verified_linked, unlinked, other_provider)
    )

    reclaim_linked_unverified.body(object(), apply=True)

    assert capsys.readouterr().out.strip() == "tenant=all reclaimed=0"


def test_reclaim_linked_unverified_tenant_filter(monkeypatch, capsys, db_test):
    linked_default = _add_google_reclaim_user(
        db_test,
        email="filter-default@example.com",
    )
    linked_acme = _add_google_reclaim_user(
        db_test,
        email="filter-acme@example.com",
        tenant="acme",
    )
    default_before = (linked_default.hashed_password, linked_default.token_version)
    _use_auth_test_session(monkeypatch, db_test)

    reclaim_linked_unverified.body(object(), tenant="acme", apply=True)

    output = capsys.readouterr().out
    assert output.strip() == "Linked unverified account reclaim applied.\ntenant=acme reclaimed=1"
    assert linked_acme.is_verified is True
    assert linked_default.is_verified is False
    assert (linked_default.hashed_password, linked_default.token_version) == default_before
