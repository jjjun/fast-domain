from types import SimpleNamespace

from fast_domain.auth.ops import Diagnostic, KeyPairResult
from fast_domain.auth.tasks.auth import (
    create_admin,
    doctor,
    generate_rs256_keypair,
    status,
)


def test_create_admin_task_delegates_to_script(monkeypatch):
    called = {}

    def fake_create_admin_user_sync():
        called["ok"] = True

    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.create_admin_user_sync",
        fake_create_admin_user_sync,
    )

    create_admin.body(object())

    assert called == {"ok": True}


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


def test_doctor_task_color_forces_colored_output(monkeypatch, capsys):
    config = SimpleNamespace()
    captured = {}

    monkeypatch.setattr("fast_domain.config.config", config)
    monkeypatch.setattr(
        "fast_domain.auth.tasks.auth.run_auth_doctor",
        lambda _config, **_kwargs: [Diagnostic("warn", "secret_key", "not configured")],
    )

    def fake_should_use_color(**kwargs):
        captured.update(kwargs)
        return kwargs["color"] is True

    monkeypatch.setattr("fast_domain.auth.tasks.auth.should_use_color", fake_should_use_color)

    doctor.body(object(), color=True)

    output = capsys.readouterr().out
    assert captured == {"color": True}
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


def test_doctor_task_no_color_wins_over_color(monkeypatch, capsys):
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

    doctor.body(object(), color=True, no_color=True)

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
    assert "def apply_auth_rs256_config(config):" in output
    assert 'private_key_path = key_dir / f"{key_id}-private.pem"' in output
    assert 'public_key_path = key_dir / f"{key_id}-public.pem"' in output
    assert 'if config.package_name == "auth":' in output
    assert "apply_auth_rs256_config(config)" in output
    assert 'key_id = "test-key"' in output
    assert 'config.auth.access_token_issuer = "auth-api"' in output
    assert 'config.auth.access_token_audience = "auth-client"' in output
    assert "config.auth.private_key" in output
    assert "config.auth.public_key" in output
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
    assert 'key_id = "test-key"' in output
    assert 'private_key_path = key_dir / f"{key_id}-private.pem"' in output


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
