"""``ai.doctor``: the invoke task and its registration."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

# The doctor imports the MCP HTTP wiring (the optional `ai` extra: mcp).
pytest.importorskip("mcp")

from tests.fixtures.ai_doctor import BASE_URL
from tests.support.config import set_logger_settings

# --- the invoke task ----------------------------------------------------------------


def _patch_doctor(monkeypatch, diagnostics, captured=None):
    # Patching fast_domain.ai.ops below can be the first import of modules that
    # create their logger at import time, so the stand-in needs logger settings.
    config = set_logger_settings(SimpleNamespace())
    monkeypatch.setattr("fast_domain.config.config", config)

    def fake_run(received_config, **kwargs):
        if captured is not None:
            captured.update(kwargs, config=received_config)
        return diagnostics

    monkeypatch.setattr("fast_domain.ai.ops.run_ai_doctor", fake_run)
    return config


def test_task_prints_the_diagnostics_and_forwards_the_base_url(monkeypatch, capsys):
    from fast_domain.ai.tasks.ai import doctor
    from fast_domain.auth.ops import Diagnostic

    captured: dict[str, Any] = {}
    config = _patch_doctor(
        monkeypatch, [Diagnostic("ok", "idp pkce", "includes S256")], captured
    )

    doctor.body(object(), base_url=BASE_URL, no_color=True)

    assert "[ok] idp pkce: includes S256" in capsys.readouterr().out
    assert captured == {
        "base_url": BASE_URL,
        "local_url": None,
        "mount": None,
        "config": config,
    }


def test_task_forwards_the_local_url(monkeypatch, capsys):
    from fast_domain.ai.tasks.ai import doctor

    captured: dict[str, Any] = {}
    config = _patch_doctor(monkeypatch, [], captured)

    doctor.body(object(), base_url=BASE_URL, local_url="http://127.0.0.1:9000")

    capsys.readouterr()
    assert captured == {
        "base_url": BASE_URL,
        "local_url": "http://127.0.0.1:9000",
        "mount": None,
        "config": config,
    }


@pytest.mark.parametrize(
    ("levels", "strict", "exits"),
    [
        (["ok", "fail"], True, True),
        (["ok", "warn", "hint"], True, False),
        (["ok", "fail"], False, False),
    ],
    ids=["strict-fail", "strict-warn-only", "lenient-fail"],
)
def test_task_strict_exit_code(monkeypatch, capsys, levels, strict, exits):
    from fast_domain.ai.tasks.ai import doctor
    from fast_domain.auth.ops import Diagnostic

    diagnostics = [Diagnostic(level, f"check {i}", "message") for i, level in enumerate(levels)]
    _patch_doctor(monkeypatch, diagnostics)

    if exits:
        with pytest.raises(SystemExit) as excinfo:
            doctor.body(object(), strict=strict)
        assert excinfo.value.code == 1
    else:
        doctor.body(object(), strict=strict)
    capsys.readouterr()


def test_task_no_color_forces_plain_output(monkeypatch, capsys):
    from fast_domain.ai.tasks.ai import doctor
    from fast_domain.auth.ops import Diagnostic

    _patch_doctor(monkeypatch, [Diagnostic("warn", "idp offline_access", "missing")])
    monkeypatch.setattr("fast_domain.ai.tasks.ai.should_use_color", lambda **kw: kw["color"] is not False)

    doctor.body(object(), no_color=True)

    output = capsys.readouterr().out
    assert "[warn] idp offline_access: missing" in output
    assert "\033[" not in output


def test_task_is_not_exposed_through_the_invoke_api():
    from fast_domain.ai.tasks.ai import doctor

    assert doctor.api_enabled is False


# --- registration through the ai feature declaration --------------------------------


def test_ai_tasks_are_declared_for_the_ai_feature_only():
    from fast_domain.config import FastDomainConfig

    config = FastDomainConfig()
    config.tasks.enable = False
    config.tasks.task_packages = None
    config.ai.enable = False
    assert "fast_domain.ai.tasks" not in config.get_task_packages()

    config.ai.enable = True
    assert "fast_domain.ai.tasks" in config.get_task_packages()


def test_the_doctor_is_registered_as_ai_doctor(monkeypatch):
    from invoke import Program

    from fast_domain.config import config
    from fast_domain.invoke.loader import load_tasks_from_config

    monkeypatch.setattr(config.tasks, "task_packages", None)
    monkeypatch.setattr(config.tasks, "enable", False)
    monkeypatch.setattr(config.auth, "enable", False)
    monkeypatch.setattr(config.arq, "enable", False)
    monkeypatch.setattr(config.info, "enable", False)
    monkeypatch.setattr(config.assets, "enable", False)
    monkeypatch.setattr(config.ai, "enable", True)

    result = load_tasks_from_config()
    collection = result.namespace if isinstance(result, Program) else result

    assert "ai.doctor" in collection.task_names


# --- the task and an extra mount (--mount) ------------------------------------------


def test_task_forwards_the_mount(monkeypatch, capsys):
    from fast_domain.ai.tasks.ai import doctor

    captured: dict[str, Any] = {}
    config = _patch_doctor(monkeypatch, [], captured)

    doctor.body(object(), base_url=BASE_URL, mount="shop")

    capsys.readouterr()
    assert captured == {
        "base_url": BASE_URL,
        "local_url": None,
        "mount": "shop",
        "config": config,
    }


def test_task_has_a_mount_option():
    from fast_domain.ai.tasks.ai import doctor

    assert "mount" in {argument.name for argument in doctor.get_arguments()}
