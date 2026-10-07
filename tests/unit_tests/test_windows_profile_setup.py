"""Unit tests for Windows PowerShell profile setup task.

Testing Guide: docs/guides/testing/README.md
- Pure command construction and unsupported-platform behavior use unit tests.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from types import SimpleNamespace

fast_domain_tasks = importlib.import_module("fast_domain.info.tasks.fast_domain")


def test_win_setup_skips_non_windows(monkeypatch):
    monkeypatch.setattr(fast_domain_tasks.platform, "system", lambda: "Linux")

    result = fast_domain_tasks.win_setup.body(None)

    assert result == {
        "installed": False,
        "reason": "unsupported-platform",
    }


def test_win_setup_invokes_bundled_installer(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("FAST_DOMAIN_TEST_SECRET", "sentinel-secret")
    monkeypatch.setenv("HTTP_PROXY", "http://proxy:8888")
    project_root = tmp_path / "project"
    project_root.mkdir()
    profile_path = tmp_path / "Microsoft.PowerShell_profile.ps1"
    installer_path = tmp_path / "install-profile.ps1"
    installer_path.write_text("# test installer", encoding="utf-8")
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(
            returncode=0,
            stdout="installed\n",
            stderr="",
        )

    monkeypatch.setattr(fast_domain_tasks.platform, "system", lambda: "Windows")
    monkeypatch.setattr(fast_domain_tasks, "_find_powershell_executable", lambda: "powershell.exe")
    monkeypatch.setattr(fast_domain_tasks, "_installer_script_path", lambda: installer_path)
    monkeypatch.setattr(fast_domain_tasks.subprocess, "run", fake_run)

    result = fast_domain_tasks.win_setup.body(
        None,
        project_root=str(project_root),
        profile_path=str(profile_path),
    )

    command, kwargs = calls[0]
    assert command == [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(installer_path),
        "-ProjectRoot",
        str(project_root.resolve()),
        "-EnableMenuComplete",
        "-ProfilePath",
        str(profile_path),
    ]
    assert {
        key: value for key, value in kwargs.items() if key != "env"
    } == {
        "check": False,
        "text": True,
        "capture_output": True,
    }
    assert "FAST_DOMAIN_TEST_SECRET" not in kwargs["env"]
    assert "HTTP_PROXY" not in kwargs["env"]
    assert result["installed"] is True
    assert result["project_root"] == str(project_root.resolve())
    assert result["installer"] == str(installer_path)
    assert capsys.readouterr().out == "installed\n"


def test_powershell_profile_scripts_are_bundled():
    script_dir = Path(fast_domain_tasks._installer_script_path()).parent

    assert (script_dir / "install-profile.ps1").is_file()
    assert (script_dir / "fast-domain-profile.ps1").is_file()
